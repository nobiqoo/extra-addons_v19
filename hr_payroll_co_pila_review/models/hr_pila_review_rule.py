# -*- coding: utf-8 -*-
from odoo import api, fields, models

SEVERITY = [('error', 'Error'), ('warning', 'Advertencia'), ('info', 'Informativo')]
RULE_GROUP = [
    ('form', 'Planilla'), ('days', 'Días'), ('ibc', 'IBC'), ('rates', 'Tarifas'),
    ('cot', 'Cotizaciones y cruce con nómina'), ('novelty', 'Novedades'), ('affiliation', 'Afiliación'),
]


class HrPilaReviewRule(models.Model):
    """Catálogo de validaciones. La lógica vive en lib/pila_rules.py; aquí se configura y se sustenta."""
    _name = 'hr.pila.review.rule'
    _description = 'Regla de revisión de PILA'
    _order = 'sequence, code'

    code = fields.Char('Código', required=True, index=True)
    name = fields.Char('Validación', required=True)
    sequence = fields.Integer(default=10)
    rule_group = fields.Selection(RULE_GROUP, 'Grupo')
    description = fields.Text('Qué valida')
    default_severity = fields.Selection(SEVERITY, 'Severidad por defecto', required=True, default='warning')
    # Campos de configuración del cliente (no se incluyen en el XML de datos, así una
    # actualización del módulo no los sobrescribe).
    enabled = fields.Boolean('Activa', default=True)
    severity = fields.Selection(SEVERITY, 'Severidad personalizada')
    tolerance = fields.Float('Tolerancia ($)', help='0 = usar la tolerancia general de Ajustes.')
    norm_ids = fields.Many2many('hr.pila.norm', 'hr_pila_rule_norm_rel', 'rule_id', 'norm_id', 'Sustento normativo')
    finding_count = fields.Integer(compute='_compute_finding_count')

    _code_uniq = models.Constraint('UNIQUE (code)', 'El código de la regla debe ser único.')

    def _compute_finding_count(self):
        data = self.env['hr.pila.review.finding']._read_group(
            [('rule_id', 'in', self.ids), ('state', '=', 'open')], ['rule_id'], ['__count'])
        counts = {rule.id: count for rule, count in data}
        for rec in self:
            rec.finding_count = counts.get(rec.id, 0)

    @api.model
    def get_config(self, date_start, date_end, company=None):
        """Configuración para el motor: activa, severidad, tolerancia y normas VIGENTES en el periodo.

        Una regla sin ninguna norma vigente que la sustente no se ejecuta: ninguna
        sugerencia sale sin soporte normativo.
        """
        vigentes = self.env['hr.pila.norm'].get_vigentes(date_start, date_end, company)
        config, unsupported = {}, []
        for rule in self.search([]):
            norms = rule.norm_ids & vigentes
            active = rule.enabled and bool(norms)
            if rule.enabled and not norms:
                unsupported.append(rule)
            config[rule.code] = {
                'active': active,
                'severity': rule.severity or rule.default_severity,
                'tolerance': rule.tolerance or None,
                'norm_text': '\n'.join(n.citation() for n in norms),
                'norm_codes': norms.mapped('code'),
                'rule_id': rule.id,
            }
        return config, unsupported

    def action_view_findings(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.display_name,
            'res_model': 'hr.pila.review.finding',
            'view_mode': 'list,form',
            'domain': [('rule_id', '=', self.id)],
        }
