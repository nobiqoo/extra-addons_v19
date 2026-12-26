# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .hr_provision_rule import SEVERITY

ISSUE_STATES = [
    ('open', 'Abierta'),
    ('justified', 'Justificada'),
    ('corrected', 'Corregida'),
]
ISSUE_ORIGINS = [
    ('rule', 'Regla'),
    ('ai', 'IA'),
    ('user', 'Usuario'),
]


class HrProvisionReviewIssue(models.Model):
    _name = 'hr.provision.review.issue'
    _description = 'Inconsistencia de la revisión de provisiones'
    _inherit = ['mail.thread', 'hr.provision.lock.mixin']
    _order = 'severity_order, review_id, id'

    review_id = fields.Many2one('hr.provision.review', string='Revisión', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='review_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='review_id.currency_id')
    line_id = fields.Many2one('hr.provision.review.line', string='Línea', ondelete='cascade', index=True)
    employee_id = fields.Many2one(related='line_id.employee_id', store=True, string='Empleado')
    identification_id = fields.Char(related='employee_id.identification_id', store=True, string='Cédula')
    contract_id = fields.Many2one(related='line_id.contract_id', store=True, string='Contrato')
    concept_id = fields.Many2one(related='line_id.concept_id', store=True, string='Concepto')
    rule_id = fields.Many2one('hr.provision.rule', string='Regla', ondelete='set null')
    rule_code = fields.Char(string='Código', index=True)
    lesson_id = fields.Many2one('hr.provision.ai.lesson', string='Lección aplicada', ondelete='set null')
    severity = fields.Selection(SEVERITY, string='Severidad', required=True, default='warning', tracking=True)
    severity_order = fields.Integer(compute='_compute_severity_order', store=True)
    message = fields.Text(string='Mensaje', required=True)
    expected_value = fields.Monetary(string='Valor esperado')
    actual_value = fields.Monetary(string='Valor real')
    difference = fields.Monetary(string='Diferencia')
    legal_ref = fields.Char(string='Norma')
    suggested_action = fields.Text(string='Acción sugerida')
    origin = fields.Selection(ISSUE_ORIGINS, string='Origen', required=True, default='rule')
    ai_request_id = fields.Many2one('hr.provision.ai.request', string='Consulta IA', ondelete='set null')
    state = fields.Selection(ISSUE_STATES, string='Estado', default='open', required=True, tracking=True)
    justification = fields.Text(string='Justificación', tracking=True)
    user_id = fields.Many2one('res.users', string='Resuelta por', tracking=True)
    resolution_date = fields.Datetime(string='Fecha de resolución')
    false_positive = fields.Boolean(string='Falso positivo', tracking=True)
    calculation_detail = fields.Html(
        string='Detalle del cálculo', compute='_compute_calculation_detail', sanitize=False,
        help='Pasos de la traza de la línea: saldo, provisiones, pagos, base (salario, variable salarial y '
             'auxilio de transporte), días y fórmula de la obligación, y saldo contable.')

    @api.depends('line_id')
    def _compute_calculation_detail(self):
        fmt = self.env['hr.provision.review']._fmt
        for issue in self:
            steps = issue.line_id.trace_ids.sorted('sequence')
            if not steps:
                issue.calculation_detail = False
                continue
            rows = Markup('').join(
                Markup('<li><strong>%s</strong>: %s <strong>= %s</strong></li>') % (
                    step.label, step.formula or '', fmt(step.result)) for step in steps)
            issue.calculation_detail = Markup('<ol class="mb-0">%s</ol>') % rows

    @api.depends('severity')
    def _compute_severity_order(self):
        order = {'error': 0, 'warning': 1, 'info': 2}
        for issue in self:
            issue.severity_order = order.get(issue.severity, 3)

    @api.depends('rule_code', 'message')
    def _compute_display_name(self):
        for issue in self:
            issue.display_name = f"{issue.rule_code or _('IA')}: {(issue.message or '')[:60]}"

    def _provision_review(self):
        return self.review_id

    def action_justify(self):
        return self._open_resolution('justified')

    def action_mark_corrected(self):
        return self._open_resolution('corrected')

    def _open_resolution(self, state):
        return {
            'type': 'ir.actions.act_window',
            'name': _('Justificar inconsistencia') if state == 'justified' else _('Marcar como corregida'),
            'res_model': 'hr.provision.issue.resolve.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_issue_ids': self.ids, 'default_state': state},
        }

    def _resolve(self, state, justification):
        if state == 'justified' and not (justification or '').strip():
            raise UserError(_("La justificación es obligatoria."))
        self.write({
            'state': state,
            'justification': justification,
            'user_id': self.env.uid,
            'resolution_date': fields.Datetime.now(),
        })
        for issue in self:
            issue.review_id.message_post(body=_(
                "%(code)s de %(employee)s (%(concept)s) %(state)s: %(text)s",
                code=issue.rule_code or _('IA'), employee=issue.employee_id.name or '-',
                concept=issue.concept_id.name or '-',
                state=dict(ISSUE_STATES)[state].lower(), text=justification or '-'))

    def action_reopen_issue(self):
        self.write({'state': 'open', 'user_id': False, 'resolution_date': False})

    def action_false_positive(self):
        self.ensure_one()
        return self.env['hr.provision.lesson.wizard']._action_open('false_positive', line=self.line_id, issue=self)

    def action_ai_missed(self):
        self.ensure_one()
        return self.env['hr.provision.lesson.wizard']._action_open('missed', line=self.line_id, issue=self)
