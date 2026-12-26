# -*- coding: utf-8 -*-
import json

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

NORM_TYPE = [
    ('ley', 'Ley'),
    ('decreto', 'Decreto'),
    ('resolucion', 'Resolución'),
    ('circular', 'Circular'),
    ('concepto', 'Concepto (DIAN / UGPP / MinTrabajo / MinSalud)'),
    ('sentencia', 'Sentencia'),
    ('codigo', 'Código / Estatuto'),
    ('otro', 'Otro'),
]
NORM_STATE = [
    ('vigente', 'Vigente'),
    ('pendiente', 'Pendiente de entrada en vigencia / por validar'),
    ('suspendida', 'Suspendida'),
    ('derogada', 'Derogada'),
]
NORM_SOURCE = [
    ('odone', 'Od.One (actualización del módulo)'),
    ('user', 'Registrada por el usuario'),
    ('ai', 'Propuesta por IA y aprobada'),
]


class HrPilaNorm(models.Model):
    """Base normativa versionada que sustenta las reglas y las sugerencias de la IA."""
    _name = 'hr.pila.norm'
    _description = 'Norma de seguridad social (base normativa PILA)'
    _order = 'sequence, code'
    _rec_name = 'display_label'

    code = fields.Char('Código', required=True, index=True,
                       help='Identificador estable que citan las reglas y la IA (ej. L1393_30).')
    name = fields.Char('Título', required=True)
    sequence = fields.Integer(default=10)
    norm_type = fields.Selection(NORM_TYPE, 'Tipo', required=True, default='ley')
    issuer = fields.Char('Entidad emisora')
    number = fields.Char('Número')
    year = fields.Integer('Año')
    article = fields.Char('Artículo(s)')
    summary = fields.Text('Regla aplicable (resumen)', required=True,
                          help='Texto corto con la regla que se aplica. Es lo que ve el usuario en el hallazgo y lo que recibe la IA.')
    full_text = fields.Text('Texto relevante', help='Extracto literal opcional; se envía a la IA cuando existe.')
    url = fields.Char('Enlace a la fuente oficial')
    date_from = fields.Date('Vigente desde')
    date_to = fields.Date('Vigente hasta')
    state = fields.Selection(NORM_STATE, 'Estado', required=True, default='vigente')
    source = fields.Selection(NORM_SOURCE, 'Origen', required=True, default='user')
    replaced_by_id = fields.Many2one('hr.pila.norm', 'Reemplazada por')
    replaces_ids = fields.One2many('hr.pila.norm', 'replaced_by_id', 'Reemplaza a')
    rule_ids = fields.Many2many('hr.pila.review.rule', 'hr_pila_rule_norm_rel', 'norm_id', 'rule_id', 'Reglas que sustenta')
    parameter_ids = fields.One2many('hr.pila.parameter', 'norm_id', 'Parámetros')
    dev_required = fields.Boolean('Requiere desarrollo',
                                  help='La norma cambia la lógica de cálculo de la nómina o de la PILA, no solo parámetros.')
    dev_note = fields.Text('Detalle del desarrollo requerido')
    approved_by_id = fields.Many2one('res.users', 'Aprobada por', readonly=True)
    approved_date = fields.Datetime('Fecha de aprobación', readonly=True)
    notes = fields.Text('Notas internas')
    company_id = fields.Many2one('res.company', 'Compañía', help='Vacío = aplica a todas las compañías.')
    display_label = fields.Char(compute='_compute_display_label', store=True)

    _code_uniq = models.Constraint('UNIQUE (code, company_id)', 'El código de la norma debe ser único.')

    @api.depends('code', 'name')
    def _compute_display_label(self):
        for rec in self:
            rec.display_label = '[%s] %s' % (rec.code or '', rec.name or '')

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for rec in self:
            if rec.date_from and rec.date_to and rec.date_to < rec.date_from:
                raise ValidationError(_('La fecha de fin de vigencia no puede ser anterior a la de inicio.'))

    def citation(self):
        """Texto con el que se cita la norma en hallazgos y Excel."""
        self.ensure_one()
        base = self.name
        if self.article and self.article not in (base or ''):
            base = '%s, %s' % (base, self.article)
        return '%s: %s' % (base, self.summary) if self.summary else base

    @api.model
    def _vigente_domain(self, date_start, date_end, company=None):
        company = company or self.env.company
        return [
            ('state', '=', 'vigente'),
            '|', ('date_from', '=', False), ('date_from', '<=', date_end),
            '|', ('date_to', '=', False), ('date_to', '>=', date_start),
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ]

    @api.model
    def get_vigentes(self, date_start, date_end, company=None):
        return self.search(self._vigente_domain(date_start, date_end, company))

    def action_mark_vigente(self):
        self.write({'state': 'vigente', 'approved_by_id': self.env.user.id,
                    'approved_date': fields.Datetime.now()})

    def action_mark_derogada(self):
        for rec in self:
            rec.write({'state': 'derogada', 'date_to': rec.date_to or fields.Date.context_today(rec)})


class HrPilaParameter(models.Model):
    """Valores normativos con vigencia (tarifas, topes, tablas)."""
    _name = 'hr.pila.parameter'
    _description = 'Parámetro normativo de PILA con vigencia'
    _order = 'code, date_from desc'

    PARAM_CODES = [
        ('IBC_MAX_SMMLV', 'Tope IBC (SMMLV)'),
        ('EXO_LIMIT_SMMLV', 'Límite exoneración art. 114-1 ET (SMMLV)'),
        ('INTEGRAL_MIN_SMMLV', 'Salario integral mínimo (SMMLV)'),
        ('INTEGRAL_FACTOR', 'Factor IBC salario integral'),
        ('NON_SALARY_LIMIT', 'Límite pagos no salariales (Ley 1393)'),
        ('HIGH_RISK_EXTRA', 'Puntos adicionales pensión alto riesgo'),
        ('CCF_RATE', 'Tarifa CCF'),
        ('SENA_RATE', 'Tarifa SENA'),
        ('ICBF_RATE', 'Tarifa ICBF'),
        ('HOURS_MONTH', 'Horas mensuales de la jornada máxima legal'),
        ('ARL_TABLE', 'Tabla de cotización riesgos laborales (JSON)'),
        ('FSP_TABLE', 'Tabla Fondo de Solidaridad Pensional (JSON)'),
    ]

    code = fields.Selection(PARAM_CODES, 'Parámetro', required=True, index=True)
    name = fields.Char('Descripción')
    value_float = fields.Float('Valor', digits=(16, 6))
    value_json = fields.Text('Tabla (JSON)',
                             help='ARL_TABLE: {"1": [min, inicial, max], ...} en %. '
                                  'FSP_TABLE: [[desde_smmlv, hasta_smmlv|null, porcentaje_total], ...]')
    date_from = fields.Date('Vigente desde', required=True)
    date_to = fields.Date('Vigente hasta')
    norm_id = fields.Many2one('hr.pila.norm', 'Norma que lo sustenta', required=True, ondelete='restrict')
    source = fields.Selection(NORM_SOURCE, 'Origen', default='user', required=True)
    note = fields.Text('Nota')
    company_id = fields.Many2one('res.company', 'Compañía')

    @api.constrains('value_json', 'code')
    def _check_json(self):
        for rec in self:
            if rec.code in ('ARL_TABLE', 'FSP_TABLE'):
                try:
                    json.loads(rec.value_json or '')
                except ValueError:
                    raise ValidationError(_('El parámetro %s requiere una tabla JSON válida.') % rec.code)

    @api.model
    def get_values(self, date_ref, company=None):
        """Devuelve {code: valor} con la fila vigente a la fecha (la de fecha de inicio más reciente)."""
        company = company or self.env.company
        rows = self.search([
            ('date_from', '<=', date_ref),
            '|', ('date_to', '=', False), ('date_to', '>=', date_ref),
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], order='date_from desc, company_id')
        res, used = {}, {}
        for row in rows:
            if row.code in res:
                continue
            if row.code in ('ARL_TABLE', 'FSP_TABLE'):
                val = json.loads(row.value_json)
                if row.code == 'ARL_TABLE':
                    val = {str(k): tuple(v) for k, v in val.items()}
                else:
                    val = [tuple(x) for x in val]
            else:
                val = row.value_float
            res[row.code] = val
            used[row.code] = row
        return res, used
