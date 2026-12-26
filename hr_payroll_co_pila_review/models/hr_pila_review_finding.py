# -*- coding: utf-8 -*-
import json

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from ..lib.pila_rules import ceil100, ceil_peso, COT_MAP
from .hr_pila_review_rule import SEVERITY

FINDING_STATE = [
    ('open', 'Abierto'),
    ('applied', 'Corrección aplicada'),
    ('accepted', 'Aceptado (corregido por fuera)'),
    ('dismissed', 'Descartado'),
]
# Campos de la línea de planilla que una sugerencia puede modificar
APPLICABLE_FIELDS = {
    'ing', 'ret', 'vsp', 'vst', 'wage_type', 'wage', 'w_hours', 'exonerated',
    'pens_rate', 'eps_rate', 'arl_rate', 'ccf_rate', 'sena_rate',
    'pens_ibc', 'eps_ibc', 'pens_total',
    'pens_cot', 'eps_cot', 'arl_cot', 'ccf_cot', 'sena_cot', 'icbf_cot',
}


class HrPilaReviewFinding(models.Model):
    _name = 'hr.pila.review.finding'
    _description = 'Hallazgo de revisión de PILA'
    _order = 'severity_order, rule_code, id'
    _rec_name = 'title'

    contribution_id = fields.Many2one('hr.contribution.form', 'Planilla', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='contribution_id.company_id', store=True)
    period_id = fields.Many2one(related='contribution_id.period_id', store=True)
    line_id = fields.Many2one('hr.contribution.form.line', 'Línea de planilla', ondelete='set null')
    line_key = fields.Char('Tipo de línea', help='main, leave:<ausencia> o line: identifica la línea aunque la planilla se recalcule.')
    contract_id = fields.Many2one('hr.contract', 'Contrato')
    employee_id = fields.Many2one('hr.employee', 'Empleado', related='contract_id.employee_id', store=True)
    rule_id = fields.Many2one('hr.pila.review.rule', 'Regla')
    rule_code = fields.Char('Código')
    source = fields.Selection([('rule', 'Regla normativa'), ('ai', 'Asistente IA')], 'Origen', default='rule', required=True)
    severity = fields.Selection(SEVERITY, 'Severidad', required=True)
    severity_order = fields.Integer(compute='_compute_severity_order', store=True)
    title = fields.Char('Hallazgo', required=True)
    message = fields.Text('Detalle')
    suggestion = fields.Text('Sugerencia')
    norm_text = fields.Text('Sustento normativo')
    norm_ids = fields.Many2many('hr.pila.norm', string='Normas citadas')
    norm_validated = fields.Boolean('Sustento verificado', default=True,
                                    help='Falso cuando la IA citó una norma que no está vigente en la base normativa.')
    field_name = fields.Char('Campo técnico')
    field_label = fields.Char('Campo', compute='_compute_field_label')
    current_value = fields.Char('Valor actual')
    expected_value = fields.Char('Valor esperado')
    difference = fields.Float('Diferencia')
    apply_field = fields.Char('Campo a corregir')
    apply_value = fields.Char('Valor sugerido (JSON)')
    can_apply = fields.Boolean(compute='_compute_can_apply')
    confidence = fields.Float('Confianza IA')
    state = fields.Selection(FINDING_STATE, 'Estado', default='open', required=True)
    resolution_note = fields.Text('Nota de resolución')
    resolved_by_id = fields.Many2one('res.users', 'Resuelto por', readonly=True)
    resolved_date = fields.Datetime('Fecha de resolución', readonly=True)
    lesson_scope = fields.Selection([
        ('contract', 'Este contrato'), ('company', 'Toda la compañía'), ('none', 'No aprender'),
    ], 'Aprender para', default='contract', required=True,
        help='Al descartar o corregir, el asistente guarda la decisión como aprendizaje: '
             'para este contrato en los próximos periodos, para toda la compañía, o no la guarda.')
    lesson_id = fields.Many2one('hr.pila.review.lesson', 'Antecedente aplicado', readonly=True,
                                help='Aprendizaje aprobado que coincidió con este hallazgo al crearlo.')
    query_count = fields.Integer('Consultas', compute='_compute_query_count')

    @api.depends('severity')
    def _compute_severity_order(self):
        order = {'error': 0, 'warning': 1, 'info': 2}
        for rec in self:
            rec.severity_order = order.get(rec.severity, 9)

    @api.depends('apply_field', 'line_id', 'state', 'contribution_id.state')
    def _compute_can_apply(self):
        for rec in self:
            rec.can_apply = bool(rec.apply_field in APPLICABLE_FIELDS and rec.line_id and rec.state == 'open'
                                 and rec.contribution_id.state == 'draft')

    @api.depends('field_name')
    def _compute_field_label(self):
        Line = self.env['hr.contribution.form.line']
        for rec in self:
            fld = Line._fields.get(rec.field_name or '')
            rec.field_label = fld.string if fld else rec.field_name

    @api.depends('title', 'rule_code', 'employee_id')
    def _compute_display_name(self):
        for rec in self:
            name = '[%s] %s' % (rec.rule_code, rec.title) if rec.rule_code else (rec.title or '')
            rec.display_name = '%s – %s' % (name, rec.employee_id.name) if rec.employee_id else name

    def _compute_query_count(self):
        data = self.env['hr.pila.ai.query']._read_group([('finding_id', 'in', self.ids)], ['finding_id'], ['__count'])
        counts = {f.id: c for f, c in data}
        for rec in self:
            rec.query_count = counts.get(rec.id, 0)

    def _resolve(self, state, note=None):
        vals = {'state': state, 'resolved_by_id': self.env.user.id, 'resolved_date': fields.Datetime.now()}
        if note and not self.resolution_note:
            vals['resolution_note'] = note
        self.write(vals)
        Lesson = self.env['hr.pila.review.lesson']
        for rec in self:
            Lesson.learn_from_finding(rec)

    def action_apply(self):
        """Aplica la corrección sugerida sobre la línea y recalcula las cotizaciones de esa línea."""
        params = self.env['ir.config_parameter'].sudo()
        eps_ee = float(params.get_param('hr_payroll_co.eps_rate_employee') or 4) / 100
        eps_er = float(params.get_param('hr_payroll_co.eps_rate_employer') or 8.5) / 100
        for rec in self:
            if not rec.can_apply:
                raise UserError(_('La sugerencia "%s" no se puede aplicar: la planilla debe estar en borrador y '
                                  'el hallazgo abierto con un campo corregible.') % rec.title)
            value = json.loads(rec.apply_value)
            line = rec.line_id
            vals = {rec.apply_field: value}
            if rec.apply_field == 'vsp' and value and not line.vsp_start:
                vals['vsp_start'] = rec.contribution_id.period_id.start
            if rec.apply_field == 'ing' and value == 'X':
                vals['k_start'] = line.contract_id.date_start
            if rec.apply_field == 'ret' and value == 'X':
                vals['k_end'] = line.contract_id.settlement_date
            if rec.apply_field == 'vst' and value and line.wage_type == 'F':
                vals['wage_type'] = 'V'
            if rec.apply_field == 'exonerated':
                vals['eps_rate'] = 0.0 if line.sln else (eps_ee if value else eps_ee + eps_er)
                vals['sena_rate'], vals['icbf_rate'] = (0.0, 0.0) if value or line.sln else (0.02, 0.03)
                if not value:
                    vals['other_ibc'] = line.ccf_ibc
            if rec.apply_field == 'sena_rate':
                vals['icbf_rate'] = 0.03 if value else 0.0
                if value and not line.other_ibc:
                    vals['other_ibc'] = line.ccf_ibc
            if rec.apply_field == 'pens_cot':
                # El total de pensión es la cotización más los aportes voluntarios (regla C05)
                vals['pens_total'] = value + (line.ap_vol_contributor or 0)
            if rec.apply_field in ('pens_ibc', 'eps_ibc'):
                vals.update({'pens_ibc': value if line.pens_ibc else 0.0, 'eps_ibc': value,
                             'arl_ibc': value if line.arl_ibc else 0.0})
            line = line.with_context(pila_review_no_learn=True)
            line.write(vals)
            if not rec.apply_field.endswith('_cot') and rec.apply_field != 'pens_total':
                line._pila_review_recompute_amounts()
            label = line._fields[rec.apply_field].string or rec.apply_field
            rec._resolve('applied', _('Corrección aplicada: %(label)s de %(before)s a %(after)s.',
                                      label=label, before=rec.current_value or '-', after=rec.expected_value or value))
        return True

    def action_accept(self):
        self._resolve('accepted')

    def action_dismiss(self):
        for rec in self:
            if not rec.resolution_note:
                raise UserError(_('Escriba en "Nota de resolución" por qué se descarta el hallazgo: queda como soporte de la revisión.'))
        self._resolve('dismissed')

    def action_reopen(self):
        self.write({'state': 'open', 'resolved_by_id': False, 'resolved_date': False})

    def action_ask_ai(self):
        """Abre una consulta al asistente sobre este hallazgo."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'res_model': 'hr.pila.ai.query', 'view_mode': 'form', 'target': 'new',
            'name': _('Consultar al asistente'),
            'context': {'default_finding_id': self.id, 'default_contribution_id': self.contribution_id.id,
                        'default_contract_id': self.contract_id.id, 'default_company_id': self.contribution_id.company_id.id,
                        'default_question': _('¿Por qué sale el hallazgo "%(title)s" y cómo lo corrijo?', title=self.title)},
        }

    def action_view_queries(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hr.pila.ai.query', 'view_mode': 'list,form',
                'name': _('Consultas'), 'domain': [('finding_id', '=', self.id)]}

    def action_open_line(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.contribution.form.line',
            'res_id': self.line_id.id,
            'view_mode': 'form',
            'target': 'new',
        }


class HrContributionFormLine(models.Model):
    _inherit = 'hr.contribution.form.line'

    pila_finding_ids = fields.One2many('hr.pila.review.finding', 'line_id', 'Hallazgos')

    @api.depends('contract_id', 'main', 'leave_id')
    def _compute_display_name(self):
        for line in self:
            kind = _('línea principal') if line.main else (line.leave_id.leave_type_id.name or _('novedad'))
            line.display_name = '%s – %s' % (line.contract_id.employee_id.name or line.contract_id.name or '', kind)
    pila_finding_count = fields.Integer('N.º de hallazgos', compute='_compute_pila_findings')
    pila_max_severity = fields.Selection(SEVERITY, 'Severidad', compute='_compute_pila_findings')

    @api.depends('pila_finding_ids.state', 'pila_finding_ids.severity')
    def _compute_pila_findings(self):
        order = {'error': 0, 'warning': 1, 'info': 2}
        for line in self:
            open_f = line.pila_finding_ids.filtered(lambda f: f.state == 'open')
            line.pila_finding_count = len(open_f)
            line.pila_max_severity = min(open_f.mapped('severity'), key=lambda s: order[s]) if open_f else False

    @api.model
    def _pila_learn_fields(self):
        return APPLICABLE_FIELDS | {
            'sln', 'ige', 'lma', 'vac_lr', 'irl', 'pens_days', 'eps_days', 'arl_days', 'ccf_days',
            'ccf_ibc', 'arl_ibc', 'other_ibc', 'icbf_rate', 'fsol', 'fsub', 'k_start', 'k_end', 'vsp_start',
        }

    def write(self, vals):
        """Los ajustes manuales a una planilla calculada quedan como aprendizaje (por aprobar)."""
        learn = self.env['hr.pila.review.lesson']._learn_adjustments_enabled() and not self.env.context.get('pila_review_no_learn')
        tracked = [f for f in vals if f in self._pila_learn_fields()] if learn else []
        before = {}
        if tracked:
            for line in self:
                if line.contribution_id.state == 'draft':
                    before[line.id] = {f: line[f] for f in tracked}
        res = super().write(vals)
        if before:
            Lesson = self.env['hr.pila.review.lesson']
            for line in self.filtered(lambda l: l.id in before):
                for f in tracked:
                    old, new = before[line.id][f], line[f]
                    if old != new and not (not old and not new):
                        Lesson.learn_from_adjustment(line, f, old, new)
        return res

    def _pila_review_recompute_amounts(self):
        """Cotización = IBC × tarifa al múltiplo de 100 superior (Decreto 1990 de 2016)."""
        for line in self:
            vals = {}
            for cot_f, ibc_f, rate_f, _label in COT_MAP:
                vals[cot_f] = ceil100((line[ibc_f] or 0) * (line[rate_f] or 0))
            vals['icbf_cot'] = ceil100((line.other_ibc or 0) * (line.icbf_rate or 0))
            vals['pens_total'] = vals['pens_cot'] + (line.ap_vol_contributor or 0)
            line.with_context(pila_review_no_learn=True).write(vals)
