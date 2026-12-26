# -*- coding: utf-8 -*-
"""Reporte de gastos (hr.expense.sheet) recuperado de Odoo 18.

Odoo 19 eliminó el reporte de gastos y aprueba/contabiliza cada gasto de forma
individual. Este modelo vuelve a agrupar los gastos en un reporte y centraliza
el flujo de aprobación en él. La contabilización y el pago se delegan a los
métodos por gasto de v19 (ya extendidos en este módulo para caja menor y
cruce de anticipos), de modo que no se generan asientos duplicados.
"""

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError

# Contexto con el que el reporte invoca las acciones de sus líneas.
# Sin él, las acciones de aprobación del gasto individual quedan bloqueadas.
SHEET_CONTEXT_KEY = 'from_expense_sheet'
# Datos de pago que la cabecera del reporte replica en todos sus gastos
PAYMENT_HEADER_FIELDS = ('payment_mode', 'payment_method_line_id', 'vendor_id')

EXPENSE_TYPES = [
    ('advance', 'Anticipo'),
    ('expense_refund', 'Reembolso de gasto'),
    ('expense_petty_cash', 'Gastos Caja Menor'),
]

# Progreso de cada estado del gasto (v19) frente a los estados del reporte (v18).
LINE_STATE_RANK = {
    'draft': 0,
    'refused': 0,
    'submitted': 1,
    'approved': 2,
    'posted': 3,
    'in_payment': 4,
    'paid': 4,
}
SHEET_STATE_BY_RANK = ['draft', 'submit', 'approve', 'post', 'done']


class HrExpenseSheet(models.Model):
    _name = 'hr.expense.sheet'
    _inherit = ['mail.thread.main.attachment', 'mail.activity.mixin']
    _description = 'Reporte de gastos'
    _order = 'create_date desc, id desc'
    _check_company_auto = True
    # El empleado puede comentar su reporte aunque ya no esté en borrador (solo lectura)
    _mail_post_access = 'read'

    @api.model
    def _default_employee_id(self):
        return self.env.user.employee_id

    @api.model
    def _default_journal_id(self):
        company = self.env.company
        if company.expense_journal_id:
            return company.expense_journal_id
        return self.env['account.journal'].search([
            *self.env['account.journal']._check_company_domain(company),
            ('type', '=', 'purchase'),
        ], limit=1)

    name = fields.Char(string='Resumen del reporte de gastos', required=True, tracking=True)
    expense_line_ids = fields.One2many(
        comodel_name='hr.expense',
        inverse_name='sheet_id',
        string='Gastos',
        copy=False,
    )
    nb_expense = fields.Integer(string='Número de gastos', compute='_compute_nb_expense')
    state = fields.Selection(
        selection=[
            ('draft', 'Borrador'),
            ('submit', 'Enviado'),
            ('approve', 'Aprobado'),
            ('post', 'Contabilizado'),
            ('done', 'Pagado'),
            ('cancel', 'Cancelado'),
        ],
        string='Estado',
        compute='_compute_state',
        store=True,
        readonly=True,
        index=True,
        required=True,
        default='draft',
        tracking=True,
        copy=False,
    )
    is_cancelled = fields.Boolean(string='Cancelado', copy=False, readonly=True)
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Compañía',
        required=True,
        readonly=True,
        default=lambda self: self.env.company,
    )
    employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Empleado',
        required=True,
        default=_default_employee_id,
        domain=[('filter_for_expense', '=', True)],
        check_company=True,
        tracking=True,
    )
    department_id = fields.Many2one(
        comodel_name='hr.department',
        related='employee_id.department_id',
        string='Departamento',
        store=True,
    )
    user_id = fields.Many2one(
        comodel_name='res.users',
        string='Gerente',
        compute='_compute_user_id',
        store=True,
        readonly=False,
        domain=lambda self: [('all_group_ids', 'in', self.env.ref('hr_expense.group_hr_expense_team_approver').id)],
        copy=False,
        tracking=True,
    )
    approval_date = fields.Datetime(string='Fecha de aprobación', readonly=True, copy=False)
    employee_journal_id = fields.Many2one(
        comodel_name='account.journal',
        string='Diario',
        compute='_compute_employee_journal_id',
        store=True,
        readonly=False,
        check_company=True,
        domain="[('type', '=', 'purchase'), ('company_id', '=', company_id)]",
        help='Diario con el que se contabilizan los gastos pagados por el empleado.',
    )

    # === Tipo de legalización (RF-04) === #
    expense_type = fields.Selection(
        selection=EXPENSE_TYPES,
        string='Tipo',
        tracking=True,
        copy=False,
    )
    expense_advance_id = fields.Many2one(
        comodel_name='hr.expense.advance',
        string='Anticipo',
        domain="[('employee_id', '=', employee_id), ('state', 'in', ('pending_legalization', 'expired'))]",
        tracking=True,
        copy=False,
    )
    expense_petty_cash_responsible_id = fields.Many2one(
        comodel_name='res.partner',
        string='Responsable caja menor',
        domain="[('petty_cash_opened', '=', True)]",
        tracking=True,
        copy=False,
    )
    petty_cash_journal_id = fields.Many2one(
        comodel_name='account.journal',
        related='expense_petty_cash_responsible_id.petty_cash_journal',
        string='Caja menor',
    )
    expense_petty_cash_fund = fields.Float(
        related='expense_petty_cash_responsible_id.petty_cash_journal.fund',
        string='Fondo caja menor',
    )

    # === Montos === #
    company_currency_id = fields.Many2one(
        comodel_name='res.currency',
        related='company_id.currency_id',
        string='Moneda',
    )
    total_amount = fields.Monetary(
        string='Total',
        currency_field='company_currency_id',
        compute='_compute_amount',
        store=True,
        tracking=True,
    )
    untaxed_amount = fields.Monetary(
        string='Base',
        currency_field='company_currency_id',
        compute='_compute_amount',
        store=True,
    )
    total_tax_amount = fields.Monetary(
        string='Impuestos',
        currency_field='company_currency_id',
        compute='_compute_amount',
        store=True,
    )
    amount_residual = fields.Monetary(
        string='Saldo pendiente',
        currency_field='company_currency_id',
        compute='_compute_amount_residual',
    )

    # === Contabilidad === #
    payment_mode = fields.Selection(
        selection=[
            ('own_account', 'Empleado (a reembolsar)'),
            ('company_account', 'Empresa'),
        ],
        string='Pagado por',
        default='own_account',
        required=True,
        tracking=True,
        help='Se replica en todos los gastos del reporte.',
    )
    selectable_payment_method_line_ids = fields.Many2many(
        comodel_name='account.payment.method.line',
        compute='_compute_selectable_payment_method_line_ids',
        compute_sudo=True,
    )
    payment_method_line_id = fields.Many2one(
        comodel_name='account.payment.method.line',
        string='Método de pago',
        domain="[('id', 'in', selectable_payment_method_line_ids)]",
        tracking=True,
        help='Método de pago de los gastos pagados por la empresa. Se replica en todos los gastos del reporte.',
    )
    vendor_id = fields.Many2one(
        comodel_name='res.partner',
        string='Proveedor',
        tracking=True,
        help='Proveedor de los gastos pagados por la empresa. Se replica en todos los gastos del reporte.',
    )
    account_move_ids = fields.One2many(
        comodel_name='account.move',
        inverse_name='expense_sheet_id',
        string='Asientos contables',
        readonly=True,
    )
    nb_account_move = fields.Integer(string='Número de asientos', compute='_compute_nb_account_move')

    # === Seguridad === #
    can_approve = fields.Boolean(string='Puede aprobar', compute='_compute_can_approve')
    cannot_approve_reason = fields.Char(string='Motivo', compute='_compute_can_approve')
    is_editable = fields.Boolean(string='Editable', compute='_compute_is_editable')

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------

    @api.depends('expense_line_ids')
    def _compute_nb_expense(self):
        for sheet in self:
            sheet.nb_expense = len(sheet.expense_line_ids)

    @api.depends('account_move_ids')
    def _compute_nb_account_move(self):
        for sheet in self:
            sheet.nb_account_move = len(sheet.account_move_ids)

    @api.depends('expense_line_ids.state', 'is_cancelled')
    def _compute_state(self):
        for sheet in self:
            if sheet.is_cancelled:
                sheet.state = 'cancel'
            elif not sheet.expense_line_ids:
                sheet.state = 'draft'
            else:
                rank = min(LINE_STATE_RANK.get(state, 0) for state in sheet.expense_line_ids.mapped('state'))
                sheet.state = SHEET_STATE_BY_RANK[rank]

    @api.depends('employee_id')
    def _compute_user_id(self):
        for sheet in self:
            employee = sheet.employee_id
            sheet.user_id = employee.expense_manager_id or employee.parent_id.user_id

    @api.depends('company_id', 'expense_type', 'expense_petty_cash_responsible_id')
    def _compute_employee_journal_id(self):
        for sheet in self:
            petty_journal = sheet.expense_petty_cash_responsible_id.petty_cash_journal
            if sheet.expense_type == 'expense_petty_cash' and petty_journal:
                sheet.employee_journal_id = petty_journal
            elif not sheet.employee_journal_id or sheet.employee_journal_id.company_id != sheet.company_id \
                    or sheet.employee_journal_id.petty_cash:
                sheet.employee_journal_id = sheet.with_company(sheet.company_id)._default_journal_id()

    @api.depends('expense_line_ids.total_amount', 'expense_line_ids.tax_amount')
    def _compute_amount(self):
        for sheet in self:
            sheet.total_amount = sum(sheet.expense_line_ids.mapped('total_amount'))
            sheet.total_tax_amount = sum(sheet.expense_line_ids.mapped('tax_amount'))
            sheet.untaxed_amount = sheet.total_amount - sheet.total_tax_amount

    @api.depends('expense_line_ids.amount_residual')
    def _compute_amount_residual(self):
        for sheet in self:
            sheet.amount_residual = sum(sheet.expense_line_ids.mapped('amount_residual'))

    @api.depends_context('uid')
    @api.depends('employee_id', 'state')
    def _compute_can_approve(self):
        for sheet in self:
            reason = sheet._get_cannot_approve_reason()
            sheet.can_approve = not reason
            sheet.cannot_approve_reason = reason

    @api.depends_context('uid')
    @api.depends('employee_id', 'state')
    def _compute_is_editable(self):
        is_manager = self.env.user.has_group('hr_expense.group_hr_expense_manager')
        for sheet in self:
            if sheet.state != 'draft':
                sheet.is_editable = False
            else:
                sheet.is_editable = is_manager or sheet.employee_id.user_id == self.env.user or sheet.can_approve

    # ------------------------------------------------------------------
    # Onchange / CRUD
    # ------------------------------------------------------------------

    @api.onchange('expense_type')
    def _onchange_expense_type(self):
        if self.expense_type != 'advance':
            self.expense_advance_id = False
        if self.expense_type != 'expense_petty_cash':
            self.expense_petty_cash_responsible_id = False

    @api.depends('company_id')
    def _compute_selectable_payment_method_line_ids(self):
        # Mismas opciones que el campo Método de pago del gasto en v19
        Expense = self.env['hr.expense']
        for sheet in self:
            sheet.selectable_payment_method_line_ids = Expense.new({
                'company_id': sheet.company_id.id,
            }).selectable_payment_method_line_ids

    @api.onchange('payment_mode')
    def _onchange_payment_mode(self):
        if self.payment_mode == 'company_account' and not self.payment_method_line_id:
            self.payment_method_line_id = self.selectable_payment_method_line_ids[:1]

    @api.onchange('employee_id')
    def _onchange_employee_id(self):
        if self.expense_advance_id and self.expense_advance_id.employee_id != self.employee_id:
            self.expense_advance_id = False

    @api.constrains('expense_type', 'expense_advance_id', 'expense_petty_cash_responsible_id')
    def _check_expense_type_data(self):
        if self.env.context.get('skip_sheet_type_check'):
            return
        for sheet in self:
            if sheet.expense_type == 'advance' and not sheet.expense_advance_id:
                raise ValidationError(_("Debe seleccionar el anticipo que legaliza el reporte '%s'.", sheet.name))
            if sheet.expense_type == 'expense_petty_cash' and not sheet.expense_petty_cash_responsible_id:
                raise ValidationError(_("Debe seleccionar el responsable de la caja menor del reporte '%s'.", sheet.name))

    @api.constrains('expense_line_ids', 'employee_id')
    def _check_employee(self):
        for sheet in self:
            other_employee_lines = sheet.expense_line_ids.filtered(lambda line: line.employee_id != sheet.employee_id)
            if other_employee_lines:
                raise ValidationError(_(
                    "Todos los gastos del reporte '%(sheet)s' deben pertenecer al empleado %(employee)s.",
                    sheet=sheet.name, employee=sheet.employee_id.name,
                ))

    @api.model_create_multi
    def create(self, vals_list):
        # Las líneas creadas en el formulario pueden traer el tipo que tenía la cabecera al agregarlas:
        # se valida después de propagar el tipo final de la cabecera.
        sheets = super(HrExpenseSheet, self.with_context(skip_sheet_type_check=True)).create(vals_list)
        sheets = sheets.with_env(self.env)
        if self.env.context.get('skip_sheet_propagation'):
            return sheets
        sheets._check_expense_type_data()
        sheets._propagate_type_to_lines()
        return sheets

    def write(self, vals):
        header_fields = {'expense_type', 'expense_advance_id', 'expense_petty_cash_responsible_id', 'employee_journal_id',
                         'payment_mode', 'payment_method_line_id', 'vendor_id'}
        if header_fields & set(vals) and not self.env.context.get('skip_sheet_propagation'):
            locked = self.filtered(lambda sheet: sheet.state != 'draft')
            if locked and (header_fields - {'employee_journal_id'}) & set(vals):
                raise UserError(_("Solo se puede cambiar el tipo de legalización y el pago de un reporte en borrador."))
        if not (header_fields & set(vals)) or self.env.context.get('skip_sheet_propagation'):
            return super().write(vals)
        # El formulario envía la cabecera y las líneas en el mismo write: las líneas aún tienen el tipo
        # anterior, así que la validación de tipo se hace después de propagar la cabecera.
        res = super(HrExpenseSheet, self.with_context(skip_sheet_type_check=True)).write(vals)
        self._check_expense_type_data()
        self.filtered(lambda sheet: sheet.state == 'draft')._propagate_type_to_lines()
        self.expense_line_ids._check_sheet_type()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_except_posted_or_approved(self):
        for sheet in self:
            if sheet.state in ('submit', 'approve', 'post', 'done'):
                raise UserError(_("No puede eliminar un reporte enviado, aprobado, contabilizado o pagado."))

    # ------------------------------------------------------------------
    # Propagación del tipo a las líneas (RF-04)
    # ------------------------------------------------------------------

    def _get_line_type_values(self):
        """Valores que heredan las líneas desde la cabecera del reporte."""
        self.ensure_one()
        values = {'payment_mode': self.payment_mode or 'own_account'}
        if self.expense_type:
            values.update({
                'type': self.expense_type,
                'advance_id': self.expense_advance_id.id if self.expense_type == 'advance' else False,
                'petty_cash_responsible_id': (
                    self.expense_petty_cash_responsible_id.id if self.expense_type == 'expense_petty_cash' else False
                ),
            })
        if self.employee_journal_id:
            values['expense_journal_id'] = self.employee_journal_id.id
        if self.payment_mode == 'company_account':
            # Solo se replica lo diligenciado en la cabecera
            if self.payment_method_line_id:
                values['payment_method_line_id'] = self.payment_method_line_id.id
            if self.vendor_id:
                values['vendor_id'] = self.vendor_id.id
        return values

    def _propagate_type_to_lines(self):
        for sheet in self:
            lines = sheet.expense_line_ids.filtered(lambda line: line.state == 'draft')
            if lines:
                lines.sudo().with_context(skip_sheet_type_check=True).write(sheet._get_line_type_values())
        # Validación una vez todas las líneas quedaron alineadas con la cabecera
        self.expense_line_ids._check_sheet_type()

    # ------------------------------------------------------------------
    # Flujo de aprobación (RF-02)
    # ------------------------------------------------------------------

    def _get_cannot_approve_reason(self):
        """Mismas reglas que el gasto: estándar de v19 + aprobadores del empleado (approvers_ids)."""
        self.ensure_one()
        if self.state != 'submit':
            return _("El reporte no está enviado.")
        # approvers_ids no es visible para el perfil público del empleado
        if self.env.user not in self.employee_id.sudo().approvers_ids:
            return _("No está autorizado para aprobar los reportes de %s.", self.employee_id.name)
        line_reasons = self.expense_line_ids._get_cannot_approve_reason()
        return next((reason for reason in line_reasons.values() if reason), False)

    def _message_post_each(self, body):
        for sheet in self:
            sheet.message_post(body=body)

    def _lines(self):
        return self.expense_line_ids.with_context(**{SHEET_CONTEXT_KEY: True})

    def _check_has_lines(self):
        for sheet in self:
            if not sheet.expense_line_ids:
                raise UserError(_("El reporte '%s' no tiene gastos.", sheet.name))

    def action_submit_sheet(self):
        self._check_has_lines()
        for sheet in self:
            if sheet.state != 'draft':
                raise UserError(_("Solo se pueden enviar reportes en borrador."))
            if sheet.employee_id.user_id != self.env.user \
                    and not self.env.user.has_group('hr_expense.group_hr_expense_team_approver'):
                raise UserError(_("Solo el empleado o un aprobador puede enviar el reporte '%s'.", sheet.name))
            if not sheet.expense_type and sheet.payment_mode != 'company_account':
                raise UserError(_("Defina el tipo de legalización del reporte '%s' antes de enviarlo.", sheet.name))
            lines = sheet._lines()
            if sheet.user_id:
                lines.sudo().write({'manager_id': sheet.user_id.id})
            lines.action_submit()
        self._petty_cash_check_fund()
        self._message_post_each(body=_("Reporte enviado para aprobación."))
        return True

    def action_approve_expense_sheets(self):
        for sheet in self:
            reason = sheet._get_cannot_approve_reason()
            if reason:
                raise UserError(reason)
        res = self._lines().action_approve()
        if isinstance(res, dict) and res.get('res_model') == 'hr.expense.approve.duplicate':
            # Gastos posiblemente duplicados: el asistente decide sobre este reporte únicamente
            res['context'] = {**(res.get('context') or {}), 'default_sheet_ids': self.ids}
            return res
        self._post_approval()
        return res

    def _do_approve_sheet(self):
        self._lines().filtered(lambda line: line.state == 'submitted')._do_approve()
        self._post_approval()

    def _post_approval(self):
        self.approval_date = fields.Datetime.now()
        self._message_post_each(body=_("Reporte aprobado."))

    def action_refuse_expense_sheets(self):
        for sheet in self:
            if sheet.state not in ('submit', 'approve'):
                raise UserError(_("Solo se pueden rechazar reportes enviados o aprobados."))
            if not self.env.user.has_group('hr_expense.group_hr_expense_team_approver'):
                raise UserError(_("Solo los aprobadores de gastos pueden rechazar reportes."))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Motivo del rechazo"),
            'res_model': 'hr.expense.sheet.refuse.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_sheet_ids': self.ids},
        }

    def _do_refuse(self, reason):
        """Rechazo: el reporte vuelve a borrador y se deja el motivo en el chatter."""
        for sheet in self:
            sheet._lines().sudo()._do_reset_approval()
            sheet.message_post(body=_("Reporte rechazado: %s", reason))
            if sheet.employee_id.user_id:
                sheet.activity_schedule(
                    'mail.mail_activity_data_todo',
                    summary=_("Reporte de gastos rechazado"),
                    note=reason,
                    user_id=sheet.employee_id.user_id.id,
                )

    def action_sheet_move_post(self):
        """Genera los asientos de las líneas con la lógica por gasto de v19 / caja menor."""
        if not self.env.user.has_group('account.group_account_invoice'):
            raise UserError(_("Solo contabilidad puede contabilizar reportes de gastos."))
        for sheet in self:
            if sheet.state != 'approve':
                raise UserError(_("Solo se pueden contabilizar reportes aprobados."))
        self._petty_cash_check_fund()
        lines = self._lines()
        company_lines = lines.filtered(lambda line: line.payment_mode == 'company_account')
        employee_lines = lines - company_lines
        if employee_lines:
            employee_lines._post_without_wizard()
        if company_lines:
            company_lines.action_post()
        self._message_post_each(body=_("Asientos contables generados."))
        return True

    def action_register_payment(self):
        moves = self.expense_line_ids.account_move_id.filtered(
            lambda move: move.state == 'posted' and move.payment_state in ('not_paid', 'partial')
        )
        if not moves:
            raise UserError(_("No hay asientos pendientes de pago en el reporte."))
        return moves.with_context(dont_redirect_to_payments=True).action_register_payment()

    def _reset_lines_to_draft(self):
        """Devuelve las líneas a borrador. Si ya están contabilizadas (solo contabilidad),
        reversa los asientos y devuelve el valor al fondo de la caja menor."""
        # Incluye las rechazadas: al restablecer un reporte cancelado sus líneas vuelven a borrador
        lines = self._lines().filtered(lambda line: line.state != 'draft')
        posted_lines = lines.filtered(lambda line: line.account_move_id.state == 'posted')
        if posted_lines:
            if not self.env.user.has_group('account.group_account_invoice'):
                raise UserError(_("Solo contabilidad puede restablecer o cancelar un reporte contabilizado."))
            moves_sudo = posted_lines.sudo().account_move_id
            try:
                with self.env.cr.savepoint():
                    # Gastos de empresa con tarjeta: romper conciliación y reversar la factura de proveedor
                    posted_lines.filtered('vendor_bill_id')._unreconcile_reverse_company_bills()
                    moves_sudo._reverse_moves(
                        default_values_list=[{'invoice_date': fields.Date.context_today(move), 'date': fields.Date.context_today(move)}
                                             for move in moves_sudo],
                        cancel=True,
                    )
            except UserError as error:
                raise UserError(_(
                    "No fue posible reversar los asientos del reporte. Si el gasto ya se cruzó con un anticipo, "
                    "rompa primero la conciliación del cruce.\n\n%s", error.args[0],
                )) from error
            for line in posted_lines.filtered(lambda l: l.type == 'expense_petty_cash'):
                journal = line.petty_cash_responsible_id.petty_cash_journal
                if journal:
                    journal.sudo().increase_fund(line.total_amount)
        draft_moves = lines.sudo().account_move_id.filtered(lambda move: move.state == 'draft')
        draft_moves.unlink()
        if lines:
            lines.sudo()._do_reset_approval()

    def action_reset_expense_sheets(self):
        for sheet in self:
            # Los gastos de empresa con tarjeta quedan pagados al contabilizar: sí se pueden restablecer
            if sheet.state == 'done' and not all(sheet.expense_line_ids.mapped('vendor_bill_id')):
                raise UserError(_("No se puede restablecer un reporte pagado."))
            if sheet.employee_id.user_id != self.env.user \
                    and not self.env.user.has_groups('hr_expense.group_hr_expense_team_approver,account.group_account_invoice'):
                raise UserError(_("No tiene permiso para restablecer el reporte '%s'.", sheet.name))
        self._reset_lines_to_draft()
        self.write({'is_cancelled': False, 'approval_date': False})
        self._message_post_each(body=_("Reporte restablecido a borrador."))
        return True

    def action_cancel_expense_sheets(self):
        for sheet in self:
            if sheet.state == 'done':
                raise UserError(_("No se puede cancelar un reporte pagado."))
        if not self.env.user.has_groups('hr_expense.group_hr_expense_team_approver,account.group_account_invoice'):
            raise UserError(_("Solo un aprobador o contabilidad puede cancelar reportes de gastos."))
        self._reset_lines_to_draft()
        self.expense_line_ids.sudo().write({'approval_state': 'refused'})
        self.write({'is_cancelled': True})
        self._message_post_each(body=_("Reporte cancelado."))
        return True

    # ------------------------------------------------------------------
    # Caja menor (RF-03)
    # ------------------------------------------------------------------

    def _petty_cash_check_fund(self):
        """El total de los gastos pendientes de contabilizar de una caja no puede superar su fondo."""
        for sheet in self.filtered(lambda s: s.expense_type == 'expense_petty_cash'):
            journal = sheet.expense_petty_cash_responsible_id.petty_cash_journal
            pending = sheet.expense_line_ids.filtered(lambda line: not line.account_move_id)
            total = sum(pending.mapped('total_amount'))
            if journal and total > journal.fund:
                raise UserError(_(
                    "El total del reporte (%(total)s) excede el fondo disponible en la caja menor %(journal)s (%(fund)s).",
                    total=total, journal=journal.display_name, fund=journal.fund,
                ))

    # ------------------------------------------------------------------
    # Acciones de navegación
    # ------------------------------------------------------------------

    def action_open_expense_view(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Gastos"),
            'res_model': 'hr.expense',
            'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
            'domain': [('id', 'in', self.expense_line_ids.ids)],
            'context': {'create': False},
        }

    def action_open_account_moves(self):
        self.ensure_one()
        action = {
            'type': 'ir.actions.act_window',
            'name': _("Asientos contables"),
            'res_model': 'account.move',
            'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
            'domain': [('id', 'in', self.account_move_ids.ids)],
            'context': {'create': False},
        }
        if len(self.account_move_ids) == 1:
            action.update(view_mode='form', views=[(False, 'form')], res_id=self.account_move_ids.id)
        return action

    # ------------------------------------------------------------------
    # Migración desde v18 (former_sheet_id)
    # ------------------------------------------------------------------

    @api.model
    def _init_payment_from_lines(self):
        """Reportes creados antes de que 'Pagado por' fuera campo de la cabecera: lo toma de sus gastos.
        Idempotente: solo ajusta reportes cuya cabecera no coincide con sus gastos pagados por la empresa."""
        sheets = self.sudo().search([('payment_mode', '=', 'own_account')]).filtered(
            lambda sheet: sheet.expense_line_ids
            and set(sheet.expense_line_ids.mapped('payment_mode')) == {'company_account'}
        )
        for sheet in sheets:
            lines = sheet.expense_line_ids
            sheet.with_context(skip_sheet_propagation=True, tracking_disable=True).write({
                'payment_mode': 'company_account',
                'payment_method_line_id': lines.payment_method_line_id.id if len(lines.payment_method_line_id) == 1 else False,
                'vendor_id': lines.vendor_id.id if len(lines.vendor_id) == 1 else False,
            })
        return True

    @api.model
    def _migrate_former_sheets(self):
        """Reconstruye los reportes de v18 a partir de hr.expense.former_sheet_id.

        Idempotente: solo agrupa gastos con former_sheet_id que aún no tengan reporte.
        """
        Expense = self.env['hr.expense'].sudo().with_context(active_test=False)
        expenses = Expense.search([('former_sheet_id', '!=', False), ('sheet_id', '=', False)])
        groups = {}
        for expense in expenses:
            key = (expense.former_sheet_id, expense.employee_id.id, expense.company_id.id)
            groups.setdefault(key, Expense)
            groups[key] |= expense
        Sheet = self.sudo().with_context(skip_sheet_propagation=True, skip_sheet_type_check=True,
                                         mail_create_nolog=True, tracking_disable=True)
        for (former_id, _employee_id, _company_id), lines in groups.items():
            types = set(lines.mapped('type')) - {False}
            expense_type = types.pop() if len(types) == 1 else False
            advances = lines.advance_id
            responsibles = lines.petty_cash_responsible_id
            company_paid = set(lines.mapped('payment_mode')) == {'company_account'}
            Sheet.create({
                'name': _("Reporte %s (migrado de v18)", former_id),
                'employee_id': lines[0].employee_id.id,
                'company_id': lines[0].company_id.id,
                'user_id': lines[0].manager_id.id,
                'expense_type': expense_type,
                'expense_advance_id': advances.id if expense_type == 'advance' and len(advances) == 1 else False,
                'expense_petty_cash_responsible_id': (
                    responsibles.id if expense_type == 'expense_petty_cash' and len(responsibles) == 1 else False
                ),
                'payment_mode': 'company_account' if company_paid else 'own_account',
                'payment_method_line_id': (
                    lines.payment_method_line_id.id if company_paid and len(lines.payment_method_line_id) == 1 else False
                ),
                'vendor_id': lines.vendor_id.id if company_paid and len(lines.vendor_id) == 1 else False,
                'expense_line_ids': [(4, line.id) for line in lines],
            })
        return True
