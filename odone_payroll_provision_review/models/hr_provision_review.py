# -*- coding: utf-8 -*-
import json
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_amount

_logger = logging.getLogger(__name__)

REVIEW_STATES = [
    ('draft', 'Borrador'),
    ('computing', 'Calculando'),
    ('computed', 'Calculada'),
    ('in_review', 'En revisión'),
    ('approved', 'Aprobada'),
]
MANUAL_BATCH_SIZE = 50
PROVISION_MODELS = [
    ('percentage', 'Por porcentajes'),
    ('consolidation', 'Consolidación'),
]


class HrProvisionReview(models.Model):
    _name = 'hr.provision.review'
    _description = 'Revisión de provisiones de nómina'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_to desc, id desc'
    _check_company_auto = True

    name = fields.Char(string='Referencia', required=True, readonly=True, copy=False, default='/')
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company,
        tracking=True)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(string='Desde', required=True, tracking=True)
    date_to = fields.Date(string='Fecha de corte', required=True, tracking=True)
    concept_ids = fields.Many2many(
        'hr.provision.concept', string='Conceptos', required=True,
        default=lambda self: self._default_concepts())
    employee_ids = fields.Many2many(
        'hr.employee', string='Empleados', check_company=True,
        help='Vacío: todos los empleados con contrato en el periodo.')
    department_ids = fields.Many2many('hr.department', string='Departamentos', check_company=True)
    contract_type_ids = fields.Many2many('hr.contract.type', string='Tipos de contrato')
    state = fields.Selection(REVIEW_STATES, string='Estado', default='draft', required=True,
                             tracking=True, copy=False)
    provision_model = fields.Selection(
        PROVISION_MODELS, string='Modelo de provisión', readonly=True, copy=False,
        help='Modelo con que la nómina provisionó, leído de la configuración de nómina al calcular.')
    tolerance_amount = fields.Monetary(
        string='Tolerancia ($)', default=lambda self: self.env.company.provision_tolerance_amount)
    tolerance_pct = fields.Float(
        string='Tolerancia (%)', default=lambda self: self.env.company.provision_tolerance_pct)
    batch_size = fields.Integer(
        string='Tamaño del lote', default=lambda self: self.env.company.provision_batch_size or 200)
    previous_review_id = fields.Many2one(
        'hr.provision.review', string='Revisión anterior', readonly=True, copy=False,
        help='Última revisión aprobada que termina el día anterior al inicio: sus saldos '
             'finales son los saldos iniciales de esta.')

    line_ids = fields.One2many('hr.provision.review.line', 'review_id', string='Líneas')
    issue_ids = fields.One2many('hr.provision.review.issue', 'review_id', string='Inconsistencias')
    move_ids = fields.One2many('hr.provision.review.move', 'review_id', string='Movimientos')
    thread_ids = fields.One2many('hr.provision.ai.thread', 'review_id', string='Conversaciones IA')

    line_count = fields.Integer(string='Número de líneas', compute='_compute_counts')
    issue_count = fields.Integer(string='Inconsistencias abiertas', compute='_compute_counts')
    issue_error_count = fields.Integer(string='Errores abiertos', compute='_compute_counts')
    issue_warning_count = fields.Integer(string='Advertencias abiertas', compute='_compute_counts')
    issue_info_count = fields.Integer(string='Informativas abiertas', compute='_compute_counts')

    total_opening = fields.Monetary(string='Saldo inicial', compute='_compute_totals', store=True)
    total_period_provision = fields.Monetary(string='Provisión del periodo', compute='_compute_totals', store=True)
    total_payments = fields.Monetary(string='Pagos y consumos', compute='_compute_totals', store=True)
    total_adjustments = fields.Monetary(string='Ajustes', compute='_compute_totals', store=True)
    total_provisioned = fields.Monetary(string='Saldo provisionado', compute='_compute_totals', store=True)
    total_recomputed = fields.Monetary(string='Obligación recalculada', compute='_compute_totals', store=True)
    total_accounting = fields.Monetary(string='Saldo contable', compute='_compute_totals', store=True)
    total_difference = fields.Monetary(string='Diferencia vs. recalculado', compute='_compute_totals', store=True)
    total_diff_accounting = fields.Monetary(string='Diferencia vs. contable', compute='_compute_totals', store=True)
    summary_html = fields.Html(string='Totales por concepto', compute='_compute_summary_html', sanitize=False)

    ai_summary = fields.Html(string='Análisis IA', readonly=True, copy=False)
    ai_analysis_date = fields.Datetime(string='Fecha del análisis', readonly=True, copy=False)
    ai_analysis_user_id = fields.Many2one('res.users', string='Pedido por', readonly=True, copy=False)
    ai_analysis_model = fields.Char(string='Modelo IA', readonly=True, copy=False)
    ai_request_ids = fields.One2many('hr.provision.ai.request', 'review_id', string='Consultas IA')
    ai_pending = fields.Boolean(string='IA en proceso', compute='_compute_ai_pending')
    compute_cron_active = fields.Boolean(
        string='Cálculo en segundo plano activo', compute='_compute_cron_active',
        help='La acción planificada que calcula por lotes está activa. En las bases neutralizadas Odoo la desactiva.')
    ai_cron_active = fields.Boolean(string='Consultas IA en segundo plano activas', compute='_compute_cron_active')

    progress = fields.Float(string='Progreso', readonly=True, copy=False)
    progress_message = fields.Char(string='Avance', readonly=True, copy=False)
    pending_contract_ids = fields.Text(string='Contratos por procesar', readonly=True, copy=False)
    justification_snapshot = fields.Text(string='Justificaciones a conservar', readonly=True, copy=False)
    compute_error = fields.Text(string='Errores del cálculo', readonly=True, copy=False)
    computed_date = fields.Datetime(string='Calculada el', readonly=True, copy=False)
    computed_by = fields.Many2one('res.users', string='Calculada por', readonly=True, copy=False)
    approved_by = fields.Many2one('res.users', string='Aprobada por', readonly=True, copy=False, tracking=True)
    approved_date = fields.Datetime(string='Aprobada el', readonly=True, copy=False)
    reopen_reason = fields.Text(string='Motivo de reapertura', readonly=True, copy=False, tracking=True)
    excel_attachment_id = fields.Many2one('ir.attachment', string='Excel', readonly=True, copy=False)

    @api.model
    def _default_concepts(self):
        concepts = self.env['hr.provision.concept'].search([])
        if self.env.company.provision_indemnity_mode == 'none':
            concepts = concepts.filtered(lambda c: c.code != 'indemnizacion')
        return concepts

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for review in self:
            if review.date_from > review.date_to:
                raise ValidationError(_("La fecha de inicio no puede ser posterior a la fecha de corte."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('hr.provision.review') or '/'
        return super().create(vals_list)

    def write(self, vals):
        locked = {'date_from', 'date_to', 'company_id', 'concept_ids', 'employee_ids', 'department_ids',
                  'contract_type_ids', 'tolerance_amount', 'tolerance_pct'}
        if locked & set(vals) and any(review.state == 'approved' for review in self):
            raise UserError(_("La revisión está aprobada: para cambiarla, reábrala con un motivo."))
        return super().write(vals)

    def unlink(self):
        if any(review.state == 'approved' for review in self):
            raise UserError(_("No se puede borrar una revisión aprobada."))
        return super().unlink()

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------

    def _compute_counts(self):
        Issue = self.env['hr.provision.review.issue']
        issues = Issue._read_group(
            [('review_id', 'in', self.ids), ('state', '=', 'open')], ['review_id', 'severity'], ['__count'])
        counts = {}
        for review, severity, count in issues:
            counts.setdefault(review.id, {})[severity] = count
        lines = dict(self.env['hr.provision.review.line']._read_group(
            [('review_id', 'in', self.ids)], ['review_id'], ['__count']))
        for review in self:
            by_severity = counts.get(review.id, {})
            review.issue_error_count = by_severity.get('error', 0)
            review.issue_warning_count = by_severity.get('warning', 0)
            review.issue_info_count = by_severity.get('info', 0)
            review.issue_count = sum(by_severity.values())
            review.line_count = lines.get(review, 0)

    @api.depends('line_ids.opening_balance', 'line_ids.period_provision', 'line_ids.payments',
                 'line_ids.adjustments', 'line_ids.closing_balance', 'line_ids.recomputed_obligation',
                 'line_ids.accounting_balance', 'line_ids.diff_recomputed', 'line_ids.diff_accounting')
    def _compute_totals(self):
        for review in self:
            lines = review.line_ids.filtered(lambda l: not l.informative)
            review.total_opening = sum(lines.mapped('opening_balance'))
            review.total_period_provision = sum(lines.mapped('period_provision'))
            review.total_payments = sum(lines.mapped('payments'))
            review.total_adjustments = sum(lines.mapped('adjustments'))
            review.total_provisioned = sum(lines.mapped('closing_balance'))
            review.total_recomputed = sum(lines.mapped('recomputed_obligation'))
            review.total_accounting = sum(lines.filtered('accounting_group_leader').mapped('accounting_balance'))
            review.total_difference = sum(lines.mapped('diff_recomputed'))
            review.total_diff_accounting = sum(lines.filtered('accounting_group_leader').mapped('diff_accounting'))

    def _concept_totals(self):
        """Totals by concept, used by the form, the Excel and the AI."""
        self.ensure_one()
        totals = []
        for concept in self.concept_ids.sorted('sequence'):
            lines = self.line_ids.filtered(lambda l, c=concept: l.concept_id == c)
            leaders = lines.filtered('accounting_group_leader')
            totals.append({
                'concept': concept.name,
                'code': concept.code,
                'informative': concept.informative,
                'lines': len(lines),
                'opening_balance': sum(lines.mapped('opening_balance')),
                'period_provision': sum(lines.mapped('period_provision')),
                'payments': sum(lines.mapped('payments')),
                'adjustments': sum(lines.mapped('adjustments')),
                'closing_balance': sum(lines.mapped('closing_balance')),
                'recomputed_obligation': sum(lines.mapped('recomputed_obligation')),
                'diff_recomputed': sum(lines.mapped('diff_recomputed')),
                'accounting_balance': sum(leaders.mapped('accounting_balance')),
                'diff_accounting': sum(leaders.mapped('diff_accounting')),
                'errors': len(lines.issue_ids.filtered(lambda i: i.severity == 'error' and i.state == 'open')),
                'warnings': len(lines.issue_ids.filtered(lambda i: i.severity == 'warning' and i.state == 'open')),
            })
        return totals

    @api.depends('line_ids', 'state')
    def _compute_summary_html(self):
        headers = [_('Concepto'), _('Saldo inicial'), _('Provisión'), _('Pagos'), _('Ajustes'),
                   _('Saldo final'), _('Recalculado'), _('Dif. recalculado'), _('Contable'),
                   _('Dif. contable'), _('Errores'), _('Advertencias')]
        keys = ['opening_balance', 'period_provision', 'payments', 'adjustments', 'closing_balance',
                'recomputed_obligation', 'diff_recomputed', 'accounting_balance', 'diff_accounting']
        for review in self:
            if not review.line_ids:
                review.summary_html = False
                continue
            rows = []
            for total in review._concept_totals():
                cells = [Markup('<td>%s%s</td>') % (
                    total['concept'], Markup(' <em>(informativo)</em>') if total['informative'] else '')]
                for key in keys:
                    value = total[key]
                    css = ' class="text-danger fw-bold"' if key.startswith('diff') and abs(value) > review.tolerance_amount else ''
                    cells.append(Markup('<td class="text-end"%s>%s</td>') % (
                        Markup(css), format_amount(self.env, value, review.currency_id)))
                cells.append(Markup('<td class="text-end">%s</td>') % total['errors'])
                cells.append(Markup('<td class="text-end">%s</td>') % total['warnings'])
                rows.append(Markup('<tr>%s</tr>') % Markup('').join(cells))
            head = Markup('').join(Markup('<th>%s</th>') % h for h in headers)
            review.summary_html = Markup(
                '<table class="table table-sm table-striped o_provision_summary"><thead><tr>%s</tr></thead>'
                '<tbody>%s</tbody></table>') % (head, Markup('').join(rows))

    def _compute_cron_active(self):
        compute_cron = self.env.ref('odone_payroll_provision_review.ir_cron_provision_review_compute',
                                    raise_if_not_found=False)
        ai_cron = self.env.ref('odone_payroll_provision_review.ir_cron_provision_ai_requests', raise_if_not_found=False)
        for review in self:
            review.compute_cron_active = bool(compute_cron and compute_cron.sudo().active)
            review.ai_cron_active = bool(ai_cron and ai_cron.sudo().active)

    def _compute_ai_pending(self):
        pending = self.env['hr.provision.ai.request'].search(
            [('review_id', 'in', self.ids), ('state', 'in', ('queued', 'running'))])
        for review in self:
            review.ai_pending = bool(pending.filtered(lambda r, rv=review: r.review_id == rv))

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------

    def _check_not_approved(self):
        for review in self:
            if review.state == 'approved':
                raise UserError(_("La revisión %s está aprobada: reábrala con un motivo para cambiarla.", review.name))

    def action_compute(self):
        """Compute the review: inline when it fits in a batch, in background batches otherwise."""
        self._check_not_approved()
        for review in self:
            contracts = review._get_contracts()
            if not contracts:
                raise UserError(_("No hay contratos con nómina en el periodo para los filtros de la revisión."))
            review._prepare_compute(contracts)
            if len(contracts) <= review.batch_size:
                review._process_pending_batches()
            elif review.compute_cron_active:
                review.message_post(body=_(
                    "Cálculo en segundo plano de %(count)s contratos, en lotes de %(size)s. "
                    "Recibirá un aviso al terminar.", count=len(contracts), size=review.batch_size))
                self.env.ref('odone_payroll_provision_review.ir_cron_provision_review_compute')._trigger()
            else:
                review.message_post(body=_(
                    "La acción planificada del cálculo en segundo plano está inactiva (las bases neutralizadas la "
                    "desactivan). Actívela o use «Procesar un lote ahora» para calcular los %(count)s contratos.",
                    count=len(contracts)))
        return True

    def action_process_batch(self):
        """Process the next batch in this request, when the background job is not available."""
        for review in self.filtered(lambda r: r.state == 'computing'):
            # Small batch: it runs inside the web request, which has a shorter time limit than the cron
            review._process_pending_batches(max_batches=1, batch_size=min(review.batch_size, MANUAL_BATCH_SIZE))
        return True

    def action_cancel_compute(self):
        for review in self.filtered(lambda r: r.state == 'computing'):
            review.write({'state': 'draft', 'pending_contract_ids': False, 'progress': 0.0,
                          'progress_message': _('Cálculo cancelado')})
            review.message_post(body=_("Cálculo cancelado por %s.", self.env.user.name))
        return True

    def action_process_ai_now(self):
        """Answer the queued AI requests of the review in this request."""
        requests = self.env['hr.provision.ai.request'].search(
            [('review_id', 'in', self.ids), ('state', '=', 'queued')])
        requests.action_process_now()
        return True

    def action_to_review(self):
        for review in self:
            if review.state != 'computed':
                raise UserError(_("Solo una revisión calculada puede pasar a revisión."))
        self.state = 'in_review'

    def action_back_to_computed(self):
        self.filtered(lambda r: r.state == 'in_review').state = 'computed'

    def action_approve(self):
        self.ensure_one()
        if self.state not in ('computed', 'in_review'):
            raise UserError(_("Solo se aprueba una revisión calculada o en revisión."))
        errors = self.issue_ids.filtered(lambda i: i.state == 'open' and i.severity == 'error')
        if errors:
            listing = '\n'.join(f"- {issue.rule_code}: {issue.line_id.employee_id.name or ''} "
                                f"{issue.line_id.concept_id.name or ''} — {issue.message}" for issue in errors[:30])
            raise UserError(_("No se puede aprobar con %(count)s errores abiertos. Corríjalos o "
                              "justifíquelos:\n%(list)s", count=len(errors), list=listing))
        warnings = self.issue_ids.filtered(lambda i: i.state == 'open' and i.severity == 'warning')
        if warnings and not self.env.context.get('provision_confirm_warnings'):
            return {
                'type': 'ir.actions.act_window',
                'name': _('Confirmar aprobación'),
                'res_model': 'hr.provision.approve.wizard',
                'view_mode': 'form',
                'target': 'new',
                'context': {'default_review_id': self.id, 'default_warning_count': len(warnings)},
            }
        self.write({'state': 'approved', 'approved_by': self.env.uid, 'approved_date': fields.Datetime.now()})
        self.message_post(body=_("Revisión aprobada con %s advertencias abiertas confirmadas.", len(warnings))
                          if warnings else _("Revisión aprobada sin inconsistencias abiertas."))
        return True

    def action_reopen(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Reabrir revisión'),
            'res_model': 'hr.provision.reopen.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_review_id': self.id},
        }

    def _reopen(self, reason):
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(_("Solo se reabre una revisión aprobada."))
        if not (reason or '').strip():
            raise UserError(_("Indique el motivo de la reapertura."))
        later = self.search([('company_id', '=', self.company_id.id), ('previous_review_id', '=', self.id),
                             ('state', '=', 'approved')], limit=1)
        if later:
            raise UserError(_("La revisión %s, aprobada, parte de los saldos de esta. Reábrala primero.", later.name))
        self.with_context(provision_unlock=True).write({
            'state': 'in_review', 'reopen_reason': reason, 'approved_by': False, 'approved_date': False})
        self.message_post(body=_("Revisión reabierta. Motivo: %s", reason))

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def _action_lines(self, name, domain=None, context=None):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': name,
            'res_model': 'hr.provision.review.line',
            'view_mode': 'list,pivot,graph,form',
            'domain': [('review_id', '=', self.id)] + (domain or []),
            'context': dict({'default_review_id': self.id}, **(context or {})),
        }

    def action_open_lines(self):
        return self._action_lines(_('Líneas de %s', self.name))

    def action_open_issues(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Inconsistencias de %s', self.name),
            'res_model': 'hr.provision.review.issue',
            'view_mode': 'list,form,pivot',
            'domain': [('review_id', '=', self.id)],
            'context': {'search_default_open': 1, 'search_default_group_severity': 1},
        }

    def action_open_moves(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Movimientos de %s', self.name),
            'res_model': 'hr.provision.review.move',
            'view_mode': 'pivot,graph,list',
            'domain': [('review_id', '=', self.id)],
        }

    def action_open_threads(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Chat IA de %s', self.name),
            'res_model': 'hr.provision.ai.thread',
            'view_mode': 'list,form',
            'domain': [('review_id', '=', self.id)],
            'context': {'default_review_id': self.id},
        }

    def action_open_chat(self):
        self.ensure_one()
        thread = self.env['hr.provision.ai.thread']._get_or_create(self, self.env['hr.provision.review.line'])
        return thread._action_open()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _notify_user(self, user, title, message, sticky=False, notification_type='success'):
        user._bus_send('simple_notification', {
            'title': title, 'message': message, 'sticky': sticky, 'type': notification_type})

    @staticmethod
    def _json_loads(value, default):
        try:
            return json.loads(value) if value else default
        except ValueError:
            return default

    def _html_list(self, items):
        return Markup('<ul>%s</ul>') % Markup('').join(Markup('<li>%s</li>') % escape(i) for i in items)
