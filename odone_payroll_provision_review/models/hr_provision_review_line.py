# -*- coding: utf-8 -*-
import json

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .hr_provision_review import PROVISION_MODELS

LINE_STATUS = [
    ('ok', 'OK'),
    ('warning', 'Advertencia'),
    ('error', 'Error'),
]
WAGE_TYPE = [
    ('ordinario', 'Ordinario'),
    ('integral', 'Integral'),
    ('aprendiz', 'Aprendiz'),
]
MOVE_KINDS = [
    ('provision', 'Provisión'),
    ('adjustment', 'Ajuste'),
    ('payment', 'Pago'),
    ('consumption', 'Consumo'),
]


class ProvisionLockMixin(models.AbstractModel):
    """Lines, traces, moves and issues of an approved review are read-only."""
    _name = 'hr.provision.lock.mixin'
    _description = 'Bloqueo de revisiones aprobadas'

    def _provision_review(self):
        return self.mapped('review_id')

    def _check_provision_lock(self):
        if self.env.context.get('provision_unlock'):
            return
        if any(review.state == 'approved' for review in self._provision_review()):
            raise UserError(_("La revisión está aprobada: sus líneas, trazas e inconsistencias no se pueden "
                              "cambiar. Reábrala con un motivo."))

    def write(self, vals):
        self._check_provision_lock()
        return super().write(vals)

    def unlink(self):
        self._check_provision_lock()
        return super().unlink()


class HrProvisionReviewLine(models.Model):
    _name = 'hr.provision.review.line'
    _description = 'Línea de revisión de provisiones'
    _inherit = ['hr.provision.lock.mixin']
    _order = 'review_id, employee_id, concept_sequence, id'
    _rec_names_search = ['employee_id', 'concept_id']

    review_id = fields.Many2one('hr.provision.review', string='Revisión', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='review_id.company_id', store=True, index=True)
    currency_id = fields.Many2one(related='review_id.currency_id')
    review_state = fields.Selection(related='review_id.state', string='Estado de la revisión')
    date_to = fields.Date(related='review_id.date_to', string='Fecha de corte', store=True)
    employee_id = fields.Many2one('hr.employee', string='Empleado', required=True, index=True)
    contract_id = fields.Many2one('hr.contract', string='Contrato', required=True, index=True)
    department_id = fields.Many2one('hr.department', string='Departamento', index=True)
    analytic_account_id = fields.Many2one('account.analytic.account', string='Cuenta analítica')
    contract_type_id = fields.Many2one('hr.contract.type', string='Tipo de contrato')
    concept_id = fields.Many2one('hr.provision.concept', string='Concepto', required=True, index=True)
    concept_code = fields.Selection(related='concept_id.code', store=True, string='Código del concepto')
    concept_sequence = fields.Integer(related='concept_id.sequence', store=True)
    provision_model = fields.Selection(PROVISION_MODELS, string='Modelo')
    informative = fields.Boolean(string='Informativa')

    date_start = fields.Date(string='Fecha de ingreso')
    settlement_date = fields.Date(string='Fecha de retiro')
    retired = fields.Boolean(string='Retirado')
    wage = fields.Monetary(string='Salario')
    wage_type = fields.Selection(WAGE_TYPE, string='Tipo de salario')
    fiscal_type_code = fields.Char(string='Tipo de cotizante')
    variable_avg = fields.Monetary(string='Promedio variable')
    transport_aid_included = fields.Boolean(string='Incluye auxilio de transporte')
    transport_aid_amount = fields.Monetary(string='Auxilio de transporte en la base')
    base_amount = fields.Monetary(string='Base')
    days_worked = fields.Float(string='Días')
    days_unpaid = fields.Float(string='Días no remunerados descontados')
    unpaid_leave_days_period = fields.Float(string='Días de licencia no remunerada en el periodo')
    salary_changed = fields.Boolean(string='Cambio de salario en el periodo')
    overtime_last_year = fields.Monetary(string='Horas extras último año')
    vacation_days_pending = fields.Float(string='Días de vacaciones pendientes')
    monthly_provisions = fields.Text(string='Provisión por mes (JSON)')

    opening_balance = fields.Monetary(string='Saldo inicial')
    period_provision = fields.Monetary(string='Provisión')
    payments = fields.Monetary(string='Pagos y consumos')
    adjustments = fields.Monetary(string='Ajustes')
    closing_balance = fields.Monetary(string='Saldo final')
    recomputed_obligation = fields.Monetary(string='Obligación recalculada')
    simulated = fields.Boolean(string='Simulada')
    simulation_error = fields.Text(string='Error de la simulación')
    diff_recomputed = fields.Monetary(string='Diferencia')
    account_id = fields.Many2one('account.account', string='Cuenta')
    partner_id = fields.Many2one('res.partner', string='Tercero')
    accounting_total = fields.Monetary(string='Saldo contable total', help='Saldo de la cuenta y el tercero al corte.')
    accounting_prior_balance = fields.Monetary(
        string='Saldo contable de periodos anteriores',
        help='Cesantías, intereses y prima: parte del saldo de la cuenta que viene de años o semestres anteriores '
             'y no se ha pagado. No se compara contra la provisión del ciclo: genera una alerta.')
    accounting_balance = fields.Monetary(
        string='Saldo contable', help='Cesantías, intereses y prima: lo causado en la cuenta en el año o semestre del '
                                      'corte. Vacaciones: saldo total de la cuenta.')
    diff_accounting = fields.Monetary(string='Diferencia contable')
    manual_entries = fields.Text(
        string='Asientos que no vienen de nómina',
        help='Asientos de la cuenta y el tercero sin nómina asociada en las fechas que se comparan (desde el inicio '
             'del año o semestre; vacaciones, desde el inicio de la revisión). Son la causa probable de una '
             'diferencia contra la contabilidad.')
    manual_entries_amount = fields.Monetary(string='Neto de asientos que no vienen de nómina')
    accounting_group_leader = fields.Boolean(
        string='Concilia la cuenta', help='Primera línea de la cuenta y el tercero: lleva los totales contables.')
    accounting_shared = fields.Boolean(string='Cuenta compartida')

    status = fields.Selection(LINE_STATUS, string='Semáforo', compute='_compute_status', store=True)
    issue_ids = fields.One2many('hr.provision.review.issue', 'line_id', string='Inconsistencias')
    open_issue_count = fields.Integer(string='Inconsistencias abiertas', compute='_compute_status', store=True)
    trace_ids = fields.One2many('hr.provision.review.trace', 'line_id', string='Traza')
    move_ids = fields.One2many('hr.provision.review.move', 'line_id', string='Movimientos')
    thread_ids = fields.One2many('hr.provision.ai.thread', 'line_id', string='Chat IA')

    has_difference = fields.Boolean(string='Con diferencia', compute='_compute_flags', store=True)
    without_provision = fields.Boolean(string='Sin provisión', compute='_compute_flags', store=True)
    retired_with_balance = fields.Boolean(string='Retirado con saldo', compute='_compute_flags', store=True)

    @api.depends('issue_ids.state', 'issue_ids.severity')
    def _compute_status(self):
        for line in self:
            open_issues = line.issue_ids.filtered(lambda i: i.state == 'open')
            line.open_issue_count = len(open_issues)
            severities = set(open_issues.mapped('severity'))
            line.status = 'error' if 'error' in severities else 'warning' if 'warning' in severities else 'ok'

    @api.depends('diff_recomputed', 'diff_accounting', 'period_provision', 'adjustments', 'retired',
                 'closing_balance', 'informative')
    def _compute_flags(self):
        for line in self:
            tolerance = line.review_id.tolerance_amount or 0.0
            line.has_difference = not line.informative and (
                abs(line.diff_recomputed) > tolerance or abs(line.diff_accounting) > tolerance)
            line.without_provision = not line.informative and not line.retired and not (
                line.period_provision or line.adjustments)
            line.retired_with_balance = line.retired and abs(line.closing_balance) > tolerance

    @api.depends('employee_id', 'concept_id')
    def _compute_display_name(self):
        for line in self:
            line.display_name = f"{line.employee_id.name or ''} · {line.concept_id.name or ''}"

    def _provision_review(self):
        return self.review_id

    def get_monthly_provisions(self):
        self.ensure_one()
        return json.loads(self.monthly_provisions or '{}')

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------

    def action_explain_difference(self):
        self.ensure_one()
        self.env['hr.provision.ai.request']._enqueue('explain', self.review_id, line=self)
        return self.action_open_chat()

    def action_open_chat(self):
        self.ensure_one()
        thread = self.env['hr.provision.ai.thread']._get_or_create(self.review_id, self)
        return thread._action_open()

    def action_ai_missed(self):
        self.ensure_one()
        return self.env['hr.provision.lesson.wizard']._action_open('missed', line=self)

    def action_open_form(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }


class HrProvisionReviewTrace(models.Model):
    _name = 'hr.provision.review.trace'
    _description = 'Traza de cálculo de provisiones'
    _inherit = ['hr.provision.lock.mixin']
    _order = 'line_id, sequence, id'

    line_id = fields.Many2one('hr.provision.review.line', string='Línea', required=True, ondelete='cascade', index=True)
    review_id = fields.Many2one(related='line_id.review_id', store=True, index=True)
    sequence = fields.Integer(string='N.º')
    step_code = fields.Selection([
        ('contract', 'Contrato'),
        ('opening', 'Saldo inicial'),
        ('provision', 'Provisión'),
        ('adjustment', 'Ajuste'),
        ('payment', 'Pago'),
        ('consumption', 'Consumo'),
        ('closing', 'Saldo final'),
        ('vacation_days', 'Días de vacaciones'),
        ('recomputed', 'Obligación recalculada'),
        ('accounting', 'Saldo contable'),
        ('difference', 'Diferencia'),
    ], string='Tipo de paso')
    label = fields.Char(string='Paso')
    formula = fields.Text(string='Fórmula')
    inputs = fields.Text(string='Valores (JSON)')
    result = fields.Float(string='Resultado', digits=(16, 2))
    source_model = fields.Char(string='Documento fuente')
    source_ids = fields.Text(string='Ids fuente (JSON)')
    legal_ref = fields.Char(string='Norma')
    source_label = fields.Char(string='Fuente', compute='_compute_source_label')

    def _provision_review(self):
        return self.line_id.review_id

    def _source_records(self):
        self.ensure_one()
        ids = json.loads(self.source_ids or '[]')
        if not self.source_model or not isinstance(ids, list) or self.source_model not in self.env:
            return None
        return self.env[self.source_model].browse(ids).exists()

    def _compute_source_label(self):
        for trace in self:
            records = trace._source_records()
            if records is None:
                trace.source_label = _('Apuntes contables') if trace.source_model == 'account.move.line' else False
                continue
            try:
                trace.source_label = ', '.join(records.mapped('display_name'))[:200]
            except Exception:  # noqa: BLE001 - no read access to the source
                trace.source_label = False

    def action_open_source(self):
        self.ensure_one()
        if self.source_model == 'account.move.line':
            data = json.loads(self.source_ids or '{}')
            return {
                'type': 'ir.actions.act_window',
                'name': _('Apuntes de la cuenta de provisión'),
                'res_model': 'account.move.line',
                'view_mode': 'list,form',
                'domain': [('account_id', '=', data.get('account_id')), ('partner_id', '=', data.get('partner_id')),
                           ('parent_state', '=', 'posted'), ('date', '<=', self.line_id.review_id.date_to)],
            }
        records = self._source_records()
        if not records:
            raise UserError(_("Este paso no tiene documento fuente."))
        action = {'type': 'ir.actions.act_window', 'res_model': records._name, 'name': self.label}
        if len(records) == 1:
            action.update(view_mode='form', res_id=records.id)
        else:
            action.update(view_mode='list,form', domain=[('id', 'in', records.ids)])
        return action


class HrProvisionReviewMove(models.Model):
    _name = 'hr.provision.review.move'
    _description = 'Movimiento de provisión del periodo'
    _inherit = ['hr.provision.lock.mixin']
    _order = 'date, id'

    review_id = fields.Many2one('hr.provision.review', string='Revisión', required=True, ondelete='cascade', index=True)
    line_id = fields.Many2one('hr.provision.review.line', string='Línea', ondelete='cascade', index=True)
    currency_id = fields.Many2one(related='review_id.currency_id')
    employee_id = fields.Many2one(related='line_id.employee_id', store=True, string='Empleado')
    department_id = fields.Many2one(related='line_id.department_id', store=True, string='Departamento')
    concept_id = fields.Many2one(related='line_id.concept_id', store=True, string='Concepto')
    payslip_id = fields.Many2one('hr.payslip', string='Nómina', index=True)
    date = fields.Date(string='Fecha')
    period_name = fields.Char(string='Periodo')
    code = fields.Char(string='Código de nómina')
    kind = fields.Selection(MOVE_KINDS, string='Tipo')
    amount = fields.Monetary(string='Valor', help='Positivo: aumenta el acumulado. Negativo: lo descarga.')
