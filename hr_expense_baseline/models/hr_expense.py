# -*- coding: utf-8 -*-

from odoo import api, Command, fields, models, _
from odoo.exceptions import ValidationError, UserError

from .hr_expense_sheet import PAYMENT_HEADER_FIELDS, SHEET_CONTEXT_KEY


class HrExpense(models.Model):
    _inherit = "hr.expense"
    
    user_id = fields.Many2one(
    comodel_name='res.users',
    string="Manager",
    compute='_compute_from_employee_id', store=True, readonly=True,
    domain=lambda self: [('groups_id', 'in', self.env.ref('hr_expense.group_hr_expense_team_approver').id)],
    copy=False,
    tracking=True,
    )
    
    partner_id = fields.Many2one("res.partner", string="Partner")

    @api.model
    def _default_expense_journal_id(self):
        """
             The journal is determining the company of the accounting entries generated from expense.
             We need to force journal company and expense sheet company to be the same.
        """
        company_journal_id = self.env.company.expense_journal_id
        if company_journal_id:
            return company_journal_id.id
        default_company_id = self.default_get(['company_id'])['company_id']
        journal = self.env['account.journal'].search([
            *self.env['account.journal']._check_company_domain(default_company_id),
            ('type', '=', 'purchase'),
        ], limit=1)
        return journal.id

    type = fields.Selection(
        [
            ("advance", "Advance"),
            ("expense_refund", "Expense Refund"),
            ("expense_petty_cash", "Expense Petty Cash"),
        ]
    )

    advance_id = fields.Many2one("hr.expense.advance")

    partner_id = fields.Many2one("res.partner")

    petty_cash_responsible_id = fields.Many2one(
        'res.partner',
        domain="[('petty_cash_opened', '=', True)]"
    )

    petty_cash_fund = fields.Float(compute="_compute_petty_cash_fund")
    expense_journal_id = fields.Many2one(
        'account.journal',
        string='Diario de gastos',
        compute='_compute_expense_journal_id',
        store=True,
        readonly=False,
        check_company=True,
        domain="[('type', '=', 'purchase'), ('company_id', '=', company_id)]",
    )

    related_employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string="Related Employee",
        related='employee_id',
        store=True,
        readonly=True,
    )

    sheet_id = fields.Many2one(
        comodel_name='hr.expense.sheet',
        string='Reporte de gastos',
        index=True,
        copy=False,
        ondelete='set null',
        check_company=True,
        tracking=True,
    )

    invoice_ref = fields.Char(
        string='Referencia de factura',
        copy=False,
        tracking=True,
        help='Número de la factura del asociado. Se copia a la referencia de factura del documento de proveedor.',
    )
    vendor_bill_id = fields.Many2one(
        comodel_name='account.move',
        string='Factura de proveedor',
        readonly=True,
        copy=False,
        index='btree_not_null',
        help='Factura de proveedor a nombre del asociado, generada para gastos pagados por la empresa '
             'con un diario configurado como "Gastos de empresa como factura de proveedor".',
    )

    @api.onchange('petty_cash_responsible_id')
    def _onchange_bank_journal_id(self):
        for record in self:
            if record.type == 'expense_petty_cash' and record.petty_cash_responsible_id:
                record.expense_journal_id = record.petty_cash_responsible_id.petty_cash_journal

    @api.depends('company_id')
    def _compute_expense_journal_id(self):
        Journal = self.env['account.journal']
        for expense in self:
            if expense.expense_journal_id and expense.expense_journal_id.company_id == expense.company_id:
                continue
            company = expense.company_id or self.env.company
            journal = company.expense_journal_id
            if not journal:
                journal = Journal.search([
                    *Journal._check_company_domain(company),
                    ('type', '=', 'purchase'),
                ], limit=1)
            expense.expense_journal_id = journal

    @api.onchange('type', 'advance_id')
    def _ocnhange_total_amount(self):
        if self.type == 'advance' and self.advance_id:
            if self.advance_id.expense_ids:
                expense_sum = sum(x.total_amount for x in self.advance_id.expense_ids)
                self.total_amount_currency = self.advance_id.amount - expense_sum
            else:
                self.total_amount_currency = self.advance_id.amount

    @api.depends('petty_cash_responsible_id.petty_cash_journal.fund')
    def _compute_petty_cash_fund(self):
        for record in self:
            if record.petty_cash_responsible_id:
                record.petty_cash_fund = record.petty_cash_responsible_id.petty_cash_journal.fund
            else:
                record.petty_cash_fund = 0.0

    @api.constrains("type", "advance_id")
    def _check_advance_id_for_advance_type(self):
        for record in self:
            if record.type == "advance" and not record.advance_id:
                raise ValidationError(
                    _("You must select an Advance for Expense of type 'Advance'.")
                )

    def _get_account_advance(self):
        return self.advance_id.account_receivable.id

    def _get_account_petty_cash(self):
        return self.petty_cash_responsible_id.petty_cash_journal.account_refund_petty_cash.id

    def _get_account_refund_expense(self):
        refund_expense_account = self.env.company.refund_expense_account
        if refund_expense_account:
            refund_expense_account.id
        else:
            raise UserError(
                _('Configure the Refund expense account in settings/account')
            )

    @api.model
    def default_get(self, fields_list):
        """RF-04: las líneas nuevas creadas desde el reporte traen el tipo de la cabecera.
        Se usa una clave propia de contexto para no contaminar otros modelos con default_type."""
        res = super().default_get(fields_list)
        sheet_defaults = self.env.context.get('expense_sheet_defaults') or {}
        field_map = {
            'type': 'type',
            'advance_id': 'advance_id',
            'petty_cash_responsible_id': 'petty_cash_responsible_id',
            'expense_journal_id': 'expense_journal_id',
            'employee_id': 'employee_id',
            'payment_mode': 'payment_mode',
            'payment_method_line_id': 'payment_method_line_id',
            'vendor_id': 'vendor_id',
        }
        for key, field_name in field_map.items():
            if sheet_defaults.get(key) and field_name in fields_list:
                res[field_name] = sheet_defaults[key]
        return res

    @api.model_create_multi
    def create(self, vals_list):
        Sheet = self.env['hr.expense.sheet']
        for vals in vals_list:
            # RF-04: la línea creada dentro de un reporte hereda el tipo de la cabecera
            if vals.get('sheet_id'):
                sheet = Sheet.browse(vals['sheet_id'])
                line_vals = sheet._get_line_type_values()
                if not vals.get('type') and sheet.expense_type:
                    vals.update(line_vals)
                else:
                    # 'Pagado por', método de pago y proveedor siempre los define la cabecera
                    vals.update({key: line_vals[key] for key in PAYMENT_HEADER_FIELDS if key in line_vals})
            if vals.get("type") == "expense_petty_cash":
                partner = self.env['res.partner'].browse(
                    vals.get("petty_cash_responsible_id"))
                if (vals.get("total_amount_currency") or 0.0) > partner.petty_cash_journal.fund:
                    raise UserError(
                        _("The total amount of the expense is greater than the fund of the petty cash responsible."))
        return super(HrExpense, self).create(vals_list)

    def write(self, vals):
        if vals.get('sheet_id') and not self.env.context.get('skip_sheet_type_check'):
            # RF-04: un gasto agregado a un reporte sin tipo toma el de la cabecera
            sheet = self.env['hr.expense.sheet'].browse(vals['sheet_id'])
            untyped = self.filtered(lambda expense: not expense.type and not vals.get('type'))
            res = super(HrExpense, self - untyped).write(vals) if self - untyped else True
            if untyped:
                line_vals = dict(vals)
                if sheet.expense_type:
                    line_vals.update(sheet._get_line_type_values())
                super(HrExpense, untyped).write(line_vals)
            return res
        return super().write(vals)

    @api.constrains('sheet_id', 'type', 'advance_id', 'petty_cash_responsible_id', 'employee_id')
    def _check_sheet_type(self):
        """RF-04: un reporte solo admite líneas del tipo (y registro relacionado) de su cabecera."""
        if self.env.context.get('skip_sheet_type_check'):
            return
        type_labels = dict(self._fields['type']._description_selection(self.env))
        for expense in self.filtered('sheet_id'):
            sheet = expense.sheet_id
            if expense.employee_id != sheet.employee_id:
                raise ValidationError(_(
                    "El gasto '%(expense)s' es de %(expense_employee)s y no se puede agregar al reporte "
                    "'%(sheet)s' de %(sheet_employee)s.",
                    expense=expense.name, expense_employee=expense.employee_id.name,
                    sheet=sheet.name, sheet_employee=sheet.employee_id.name,
                ))
            if not sheet.expense_type:
                continue
            if expense.type != sheet.expense_type:
                raise ValidationError(_(
                    "El gasto '%(expense)s' es de tipo '%(expense_type)s' y el reporte '%(sheet)s' es de tipo "
                    "'%(sheet_type)s'. Un reporte no puede mezclar anticipos, reembolsos y caja menor.",
                    expense=expense.name, expense_type=type_labels.get(expense.type, _('Sin tipo')),
                    sheet=sheet.name, sheet_type=type_labels.get(sheet.expense_type),
                ))
            if sheet.expense_type == 'advance' and expense.advance_id != sheet.expense_advance_id:
                raise ValidationError(_(
                    "El gasto '%(expense)s' legaliza el anticipo %(expense_advance)s y el reporte '%(sheet)s' "
                    "legaliza el anticipo %(sheet_advance)s.",
                    expense=expense.name, expense_advance=expense.advance_id.display_name or '-',
                    sheet=sheet.name, sheet_advance=sheet.expense_advance_id.display_name,
                ))
            if sheet.expense_type == 'expense_petty_cash' \
                    and expense.petty_cash_responsible_id != sheet.expense_petty_cash_responsible_id:
                raise ValidationError(_(
                    "El gasto '%(expense)s' es de la caja menor de %(expense_resp)s y el reporte '%(sheet)s' "
                    "es de la caja menor de %(sheet_resp)s.",
                    expense=expense.name, expense_resp=expense.petty_cash_responsible_id.display_name or '-',
                    sheet=sheet.name, sheet_resp=sheet.expense_petty_cash_responsible_id.display_name,
                ))

    # ------------------------------------------------------------------
    # RF-02: el flujo de aprobación se hace solo desde el reporte de gastos
    # ------------------------------------------------------------------

    def _check_action_from_sheet(self):
        if self.env.context.get(SHEET_CONTEXT_KEY):
            return
        raise UserError(_(
            "Los gastos se envían, aprueban, contabilizan y pagan desde el reporte de gastos. "
            "Agregue el gasto a un reporte con la acción 'Agregar al reporte'."
        ))

    def action_submit(self):
        self._check_action_from_sheet()
        return super().action_submit()

    def _can_be_autovalidated(self):
        # Como en v18, enviar el reporte nunca lo aprueba: la aprobación siempre se hace en el reporte.
        if self.env.context.get(SHEET_CONTEXT_KEY):
            return False
        return super()._can_be_autovalidated()

    def action_approve(self):
        self._check_action_from_sheet()
        return super().action_approve()

    def action_refuse(self):
        self._check_action_from_sheet()
        return super().action_refuse()

    def action_pay(self):
        self._check_action_from_sheet()
        return super().action_pay()

    def action_reset(self):
        self._check_action_from_sheet()
        return super().action_reset()

    def action_open_add_to_sheet_wizard(self):
        """RF-05: abre el asistente 'Agregar al reporte' con los gastos seleccionados."""
        if not self:
            raise UserError(_("Seleccione al menos un gasto."))
        self.env['hr.expense.sheet.add.wizard']._check_expenses(self)
        return {
            'type': 'ir.actions.act_window',
            'name': _("Agregar al reporte"),
            'res_model': 'hr.expense.sheet.add.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_expense_ids': self.ids},
        }
    
    def _prepare_receipts_vals(self):
        """En v19 el estándar crea un recibo (in_receipt) por empleado con el empleado como socio.
        Se mantiene el comportamiento de v18: una factura de proveedor por gasto con el asociado."""
        return [expense._prepare_bills_vals() for expense in self.sudo()]

    def _prepare_bills_vals(self):
        self.ensure_one()
        employee = self.employee_id
        values = {
            **self._prepare_move_vals(),
            'expense_id': self.id,
            'journal_id': self.expense_journal_id.id,
            'ref': self.invoice_ref or self.name,
            'move_type': 'in_invoice',
            # El socio de la factura es el asociado; la línea por pagar va al empleado (account.move.line)
            'partner_id': (self.partner_id or employee._get_expense_partner()).id,
            'currency_id': self.company_currency_id.id,
            'line_ids': [Command.create(self._prepare_move_lines_vals())],
            'partner_bank_id': employee.primary_bank_account_id.id,
            'attachment_ids': [
                Command.create(attachment.copy_data({'res_model': 'account.move', 'res_id': False, 'raw': attachment.raw})[0])
                for attachment in self.attachment_ids
            ],
            'company_id': self.company_id.id,
        }
        self._check_and_approve_advance()
        return values
    
    def _prepare_move_lines_vals(self):
        values = super(HrExpense, self)._prepare_move_lines_vals()
        values['partner_id'] = self.partner_id.id
        return values

    def _prepare_payments_vals(self):
        """Gasto pagado por la empresa: el estándar solo usa el Proveedor (vendor_id).
        Si está vacío se usa el Asociado para que el asiento y el pago no queden sin tercero."""
        move_vals, payment_vals = super()._prepare_payments_vals()
        if not self.vendor_id and self.partner_id:
            move_vals['partner_id'] = self.partner_id.id
            payment_vals['partner_id'] = self.partner_id.id
            for command in move_vals.get('line_ids', []):
                command[2]['partner_id'] = self.partner_id.id
        return move_vals, payment_vals

    # ------------------------------------------------------------------
    # Gasto pagado por la empresa con tarjeta: factura de proveedor + pago
    # ------------------------------------------------------------------

    def _is_company_bill_flow(self):
        """El gasto pagado por la empresa genera factura de proveedor al asociado y pago a nombre del banco
        cuando el diario del método de pago tiene activa la casilla 'Gastos de empresa como factura de proveedor'."""
        self.ensure_one()
        return self.payment_mode == 'company_account' and self.payment_method_line_id.journal_id.expense_company_bill

    def _get_company_bill_card_account(self):
        """RN-03: cuenta de pago del método de pago; si no existe, la cuenta por defecto del diario."""
        self.ensure_one()
        return self.payment_method_line_id.payment_account_id or self.payment_method_line_id.journal_id.default_account_id

    def _check_company_bill_flow(self):
        """RN-01, RN-02, RN-03: se valida todo antes de crear cualquier documento."""
        errors = []
        for expense in self:
            if not expense.partner_id:
                errors.append(_("- %(expense)s: falta el Asociado (tercero de la factura de proveedor).",
                                expense=expense.name))
            if not expense.vendor_id:
                errors.append(_("- %(expense)s: falta el Proveedor (banco emisor de la tarjeta).",
                                expense=expense.name))
            if not expense._get_company_bill_card_account():
                errors.append(_("- %(expense)s: el método de pago '%(method)s' no tiene cuenta de pago y el diario "
                                "'%(journal)s' no tiene cuenta por defecto.",
                                expense=expense.name, method=expense.payment_method_line_id.display_name,
                                journal=expense.payment_method_line_id.journal_id.display_name))
            if not expense.expense_journal_id:
                errors.append(_("- %(expense)s: falta el Diario de gastos (diario de la factura de proveedor).",
                                expense=expense.name))
        if errors:
            raise UserError(_("No se puede contabilizar:\n%s", "\n".join(errors)))

    def _prepare_company_bill_vals(self):
        """RN-04/05/06: una factura por gasto, a nombre del asociado, en la moneda del gasto
        y con impuestos incluidos para que el total sea igual al total del gasto."""
        self.ensure_one()
        line_vals = self._prepare_move_lines_vals()
        if self.currency_id != self.company_currency_id:
            # price_unit del gasto está en moneda de la compañía
            line_vals.update(quantity=1, price_unit=self.total_amount_currency)
        return {
            'name': '/',
            'move_type': 'in_invoice',
            'expense_id': self.id,
            'journal_id': self.expense_journal_id.id,
            'partner_id': self.partner_id.id,
            'ref': self.invoice_ref or self.name,
            'invoice_date': self.date,
            'date': self.date,
            'currency_id': self.currency_id.id,
            'company_id': self.company_id.id,
            'invoice_line_ids': [Command.create(line_vals)],
            'attachment_ids': [
                Command.create(attachment.copy_data({'res_model': 'account.move', 'res_id': False, 'raw': attachment.raw})[0])
                for attachment in self.attachment_ids
            ],
        }

    def _prepare_company_bill_payment_vals(self, bill):
        """Asiento de pago en el diario de la tarjeta: salda la por pagar del asociado contra
        la cuenta de la tarjeta a nombre del banco (Proveedor del gasto)."""
        self.ensure_one()
        payable_lines = bill.line_ids.filtered(lambda line: line.display_type == 'payment_term')
        balance = -sum(payable_lines.mapped('balance'))
        amount_currency = -sum(payable_lines.mapped('amount_currency'))
        line_name = self._get_move_line_name()
        return {
            **self._prepare_move_vals(),
            'move_type': 'entry',
            'date': self.date,
            'ref': self.invoice_ref or self.name,
            'journal_id': self.payment_method_line_id.journal_id.id,
            'partner_id': self.vendor_id.id,
            'currency_id': self.currency_id.id,
            'company_id': self.company_id.id,
            'line_ids': [
                Command.create({
                    'name': line_name,
                    'account_id': payable_lines[:1].account_id.id,
                    'partner_id': self.partner_id.id,
                    'balance': balance,
                    'amount_currency': amount_currency,
                    'currency_id': self.currency_id.id,
                }),
                Command.create({
                    'name': line_name,
                    'account_id': self._get_company_bill_card_account().id,
                    'partner_id': self.vendor_id.id,
                    'balance': -balance,
                    'amount_currency': -amount_currency,
                    'currency_id': self.currency_id.id,
                }),
            ],
        }

    def _create_company_bill_moves(self):
        """Crea, publica y concilia la factura de proveedor y el asiento de pago con tarjeta de cada gasto."""
        self._check_company_bill_flow()
        AccountMove = self.env['account.move'].sudo()
        payment_moves = AccountMove
        for expense in self:
            bill = AccountMove.create(expense._prepare_company_bill_vals())
            bill._message_set_main_attachment_id(bill.attachment_ids, force=True, filter_xml=False)
            bill.action_post()
            if bill.currency_id.compare_amounts(bill.amount_total, expense.total_amount_currency):
                raise UserError(_(
                    "El total de la factura de proveedor (%(bill)s) no coincide con el total del gasto "
                    "%(expense)s (%(total)s). Revise los impuestos del gasto.",
                    bill=bill.amount_total, expense=expense.name, total=expense.total_amount_currency,
                ))
            payment_move = AccountMove.create(expense._prepare_company_bill_payment_vals(bill))
            payment_move.action_post()
            account = bill.line_ids.filtered(lambda line: line.display_type == 'payment_term').account_id
            (bill.line_ids + payment_move.line_ids).filtered(
                lambda line: line.account_id == account and not line.reconciled
            ).reconcile()
            expense.sudo().vendor_bill_id = bill
            bill.message_post(body=_(
                "Factura generada desde el gasto %(expense)s, pagada con tarjeta en el asiento %(payment)s.",
                expense=expense._get_html_link(), payment=payment_move._get_html_link(),
            ))
            payment_moves |= payment_move
        return payment_moves

    def _create_company_paid_moves(self):
        bill_flow_expenses = self.filtered(lambda expense: expense._is_company_bill_flow())
        moves = super(HrExpense, self - bill_flow_expenses)._create_company_paid_moves()
        if bill_flow_expenses:
            moves |= bill_flow_expenses._create_company_bill_moves()
        return moves

    def _unreconcile_reverse_company_bills(self):
        """RN-07: rompe la conciliación entre la factura y el pago con tarjeta y reversa la factura.
        El asiento de pago (account_move_id) se reversa en action_reset."""
        bills = self.sudo().vendor_bill_id.filtered(lambda move: move.state == 'posted')
        payment_moves = self.sudo().account_move_id.filtered(lambda move: move.state == 'posted')
        (bills + payment_moves).line_ids.filtered('reconciled').remove_move_reconcile()
        if bills:
            bills._reverse_moves(
                default_values_list=[{'invoice_date': fields.Date.context_today(bill), 'date': fields.Date.context_today(bill)}
                                     for bill in bills],
                cancel=True,
            )
        self.sudo().vendor_bill_id.filtered(lambda move: move.state == 'draft').unlink()

    def _do_reset_approval(self):
        self.sudo().write({'vendor_bill_id': False})
        return super()._do_reset_approval()

    def action_reset(self):
        """RN-07: el estándar no permite restablecer un gasto con asiento publicado. Para los gastos de
        empresa con tarjeta se rompe la conciliación, se reversan la factura y el pago y luego se
        restablece el gasto con el flujo estándar."""
        bill_flow_expenses = self.filtered(
            lambda expense: expense.vendor_bill_id and expense.account_move_id.state == 'posted'
        )
        if bill_flow_expenses:
            if not all(bill_flow_expenses.mapped('can_reset')):
                raise UserError(_("Only HR Officers, accountants, or the concerned employee can reset to draft."))
            payment_moves = bill_flow_expenses.sudo().account_move_id
            bill_flow_expenses._unreconcile_reverse_company_bills()
            payment_moves._reverse_moves(
                default_values_list=[{'date': fields.Date.context_today(move)} for move in payment_moves],
                cancel=True,
            )
        return super().action_reset()

    def action_open_account_move(self):
        self.ensure_one()
        if self.vendor_bill_id:
            return self.vendor_bill_id._get_records_action(name=self.vendor_bill_id.name)
        return super().action_open_account_move()

    def action_open_card_payment(self):
        self.ensure_one()
        return self.account_move_id._get_records_action(name=self.account_move_id.name)

    def _get_default_expense_sheet_values(self):
        res = super(HrExpense, self)._get_default_expense_sheet_values()
        expense_obj = self.env['hr.expense']
        for value in res:
            ids = []
            for line in value.get('expense_line_ids', []):
                ids += line[2]
            expense_ids = expense_obj.search([('id', 'in', ids)])
            if expense_ids:
                value['employee_journal_id'] = expense_ids[-1].expense_journal_id.id
        return res

    def _post_without_wizard(self):
        self._check_can_create_move()
        self._check_petty_cash_fund()
        today = fields.Date.context_today(self)
        employee_expenses = self.filtered(lambda expense: expense.payment_mode == 'own_account')
        grouped_expenses = {}

        for expense in employee_expenses:
            company = expense.company_id
            journal = expense.expense_journal_id or company.expense_journal_id
            if not journal:
                company_domain = self.env['account.journal']._check_company_domain(company)
                journal = self.env['account.journal'].search([
                    *company_domain,
                    ('type', '=', 'purchase'),
                ], limit=1)
            key = (company.id, journal.id)
            if key not in grouped_expenses:
                grouped_expenses[key] = {
                    'company': company,
                    'journal': journal,
                    'expenses': self.env['hr.expense'],
                }
            grouped_expenses[key]['expenses'] |= expense

        for group in grouped_expenses.values():
            company = group['company']
            journal = group['journal']
            expenses = group['expenses'].with_company(company)
            expense_receipt_vals_list = [
                {
                    **new_receipt_vals,
                    'journal_id': journal.id,
                    # Cada gasto se contabiliza con su propia fecha
                    'invoice_date': expense.date or today,
                    'date': expense.date or today,
                }
                for expense, new_receipt_vals in zip(expenses, expenses._prepare_receipts_vals())
            ]
            moves = self.env['account.move'].sudo().create(expense_receipt_vals_list)
            for move in moves:
                move._message_set_main_attachment_id(move.attachment_ids, force=True, filter_xml=False)
            moves.action_post()
        employee_expenses._process_posted_expense_moves()

    def _check_and_approve_advance(self):
        """Marcar el anticipo como aprobado si ya fue legalizado completamente."""
        for expense in self:
            advance = expense.advance_id
            if not advance:
                continue
            total_gastos = sum(exp.total_amount for exp in self.env['hr.expense'].search([('advance_id', '=', advance.id)]))
            if total_gastos >= advance.amount and advance.state != 'approved':
                advance.state = 'approved'
                
    @api.depends('employee_id', 'employee_id.department_id')
    def _compute_from_employee_id(self):
        for sheet in self:
            sheet.department_id = sheet.employee_id.department_id
            sheet.user_id = sheet.employee_id.expense_manager_id or sheet.employee_id.parent_id.user_id


    def set_to_paid(self):
        if self.type == "expense_petty_cash":
            expense_journal = self.petty_cash_responsible_id.petty_cash_journal
            expense_journal.increase_fund(self.total_amount_currency)
        super().set_to_paid()
    
    def _calculate_advance_state(self):
        self.ensure_one()
        advance_id = self.advance_id
        expense_ids = self.env['hr.expense'].search([
            ('advance_id', '=', advance_id.id),
            ('state', 'in', ('in_payment', 'paid')),
        ])
        amount_expenses = sum(expense_ids.mapped('total_amount'))
        if amount_expenses >= advance_id.local_amount:
            state = 'approved'
        else:
            state = 'pending_legalization'
        return state

    def _check_can_approve(self):
        super()._check_can_approve()
        # Por gasto: un conjunto vacío (p. ej. gastos sin gerente filtrados en write) no debe fallar
        for expense in self:
            if self.env.user not in expense.employee_id.sudo().approvers_ids:
                raise UserError(
                    _("You are not allowed to approve this expense sheet."))
    
    def activity_update(self):
        reports_requiring_feedback = self.env['hr.expense']
        reports_activity_unlink = self.env['hr.expense']
        for expense_report in self:
            if expense_report.state == 'submit':
                expense_report.activity_schedule(
                    'hr_expense.mail_act_expense_approval',
                    user_id=expense_report.sudo()._get_responsible_for_approval().id or self.env.user.id)
            elif expense_report.state == 'approved':
                reports_requiring_feedback |= expense_report
            elif expense_report.state in {'draft', 'cancel'}:
                reports_activity_unlink |= expense_report
        if reports_requiring_feedback:
            reports_requiring_feedback.activity_feedback(['hr_expense.mail_act_expense_approval'])
        if reports_activity_unlink:
            reports_activity_unlink.activity_unlink(['hr_expense.mail_act_expense_approval'])

    def _check_petty_cash_fund(self):
        for expense in self.filtered(lambda e: e.type == 'expense_petty_cash' and not e.account_move_id):
            if expense.total_amount > expense.petty_cash_fund:
                raise UserError(_(
                    "El total del gasto (%s) excede el fondo disponible en la caja menor (%s)."
                ) % (expense.total_amount, expense.petty_cash_fund))

    def _process_posted_expense_moves(self):
        """Caja menor y cruce de anticipos después de contabilizar.
        En v18 se hacía en action_sheet_move_post de la hoja de gastos, que no existe en v19."""
        for expense in self.filtered('account_move_id'):
            if expense.type == 'expense_petty_cash':
                petty_cash_journal = expense.petty_cash_responsible_id.petty_cash_journal
                if petty_cash_journal:
                    petty_cash_journal.fund -= expense.total_amount
                continue

            if expense.type != 'advance':
                continue

            move_anticipo = expense.advance_id.voucher_out
            if not move_anticipo:
                continue

            # La cuenta del anticipo es la configurada en el anticipo (p. ej. 1330 del PUC, que es
            # activo corriente y no por cobrar): filtrar por tipo de cuenta dejaba el cruce sin hacer.
            advance_account = expense.advance_id.account_receivable
            if advance_account and not advance_account.reconcile:
                raise UserError(_(
                    "La cuenta de anticipos %s debe permitir conciliación para cruzar el anticipo %s con el gasto.",
                    advance_account.display_name, expense.advance_id.name,
                ))

            def _open_receivable_lines():
                return move_anticipo.line_ids.filtered(
                    lambda l: (l.account_id == advance_account if advance_account
                               else l.account_id.account_type == 'asset_receivable')
                    and l.balance > 0
                    and not l.full_reconcile_id
                    and abs(l.amount_residual) > 0
                )

            anticipo_restante = sum(abs(l.amount_residual) for l in _open_receivable_lines())

            move_gastos = expense.account_move_id.filtered(lambda m: m.move_type in ('in_invoice', 'entry'))
            employee_partner = expense.employee_id._get_expense_partner()

            for move_gasto in move_gastos:
                if anticipo_restante <= 0:
                    break

                lines_gasto = move_gasto.line_ids.filtered(
                    lambda l: l.account_id
                    and l.account_id.account_type in ('liability', 'liability_payable')
                    and not l.full_reconcile_id
                    and abs(l.amount_residual) > 0
                )
                if not lines_gasto:
                    continue

                gasto_residual = sum(abs(l.amount_residual) for l in lines_gasto)
                cruce = min(anticipo_restante, gasto_residual)
                if cruce <= 0:
                    continue

                receivable_lines_open = _open_receivable_lines()
                if not receivable_lines_open:
                    break
                receivable_account = receivable_lines_open[0].account_id

                company = self.env.company
                if (not company.expenses_journal_id):
                    raise UserError(_(
                        "Debe configurar un díario para cruce de gastos en la compañía."
                    ))
                else:
                    cross_journal = company.expenses_journal_id.id

                inter_move = self.env['account.move'].create({
                    'move_type': 'entry',
                    'ref': f'Cruzamiento {expense.name}',
                    'date': move_gasto.date or fields.Date.context_today(expense),
                    'journal_id': cross_journal,
                    'line_ids': [
                        (0, 0, {
                            'name': 'Cruce anticipo',
                            'account_id': receivable_account.id,
                            'credit': cruce,
                            'debit': 0.0,
                            'partner_id': employee_partner.id,
                        }),
                        (0, 0, {
                            'name': 'Cruce gasto',
                            'account_id': lines_gasto[0].account_id.id,
                            'debit': cruce,
                            'credit': 0.0,
                            'partner_id': employee_partner.id,
                        }),
                    ]
                })
                inter_move.action_post()

                anticipo_open = _open_receivable_lines()
                inter_anticipo_line = inter_move.line_ids.filtered(
                    lambda l: l.account_id.id == receivable_account.id and l.credit > 0
                )
                if anticipo_open and inter_anticipo_line:
                    (anticipo_open + inter_anticipo_line).reconcile()

                payable_open = move_gasto.line_ids.filtered(
                    lambda l: l.account_id
                    and l.account_id.account_type in ('liability', 'liability_payable')
                    and not l.full_reconcile_id
                    and abs(l.amount_residual) > 0
                )
                inter_gasto_line = inter_move.line_ids.filtered(
                    lambda l: l.account_id.id == lines_gasto[0].account_id.id and l.debit > 0
                )
                if payable_open and inter_gasto_line:
                    (payable_open + inter_gasto_line).reconcile()

                anticipo_restante -= cruce

            if expense.advance_id and expense.advance_id.state not in ('approved', 'expired'):
                expense.advance_id.state = expense._calculate_advance_state()

    def action_post(self):
        self._check_action_from_sheet()
        self._check_petty_cash_fund()
        company_expenses = self.filtered(lambda expense: expense.payment_mode == 'company_account')
        res = super().action_post()
        company_expenses._process_posted_expense_moves()
        return res

    def _do_approve(self, check=True):
        if check:
            self._check_can_approve()
        sheets_to_approve = self.filtered(lambda s: s.state in {'submitted', 'draft'})
        for sheet in sheets_to_approve:
            sheet.write({
                'approval_state': 'approved',
                'user_id': sheet. user_id.id or self.env.user.id,
                'approval_date': fields.Date.context_today(sheet),
            })
        self.activity_update()


class HrExpensePostWizard(models.TransientModel):
    _inherit = 'hr.expense.post.wizard'

    @api.model
    def _default_journal_id(self):
        expenses = self.env['hr.expense'].browse(self.env.context.get('active_ids', []))
        expense_journal = expenses.expense_journal_id
        if len(expense_journal) == 1:
            return expense_journal.id
        return super()._default_journal_id()

    def action_post_entry(self):
        expenses = self.env['hr.expense'].browse(self.env.context.get('active_ids', []))
        expenses._check_petty_cash_fund()
        res = super().action_post_entry()
        expenses._process_posted_expense_moves()
        return res
