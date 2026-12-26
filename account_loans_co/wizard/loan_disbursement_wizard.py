# -*- coding: utf-8 -*-
from odoo import _, api, Command, fields, models
from odoo.exceptions import UserError


class AccountLoanDisbursementWizard(models.TransientModel):
    _name = 'account.loan.disbursement.wizard'
    _description = 'Causar desembolso de préstamo'

    loan_id = fields.Many2one('account.loan', string='Préstamo', required=True, readonly=True)
    company_id = fields.Many2one(related='loan_id.company_id')
    currency_id = fields.Many2one(related='loan_id.currency_id')
    partner_id = fields.Many2one(related='loan_id.partner_id', string='Entidad financiera')
    amount_borrowed = fields.Monetary(related='loan_id.amount_borrowed', string='Cantidad prestada')
    date = fields.Date(
        string='Fecha de desembolso', required=True,
        compute='_compute_from_loan', store=True, readonly=False, precompute=True)
    journal_id = fields.Many2one(
        'account.journal', string='Diario de banco', required=True, check_company=True,
        domain="[('type', '=', 'bank')]",
        compute='_compute_from_loan', store=True, readonly=False, precompute=True)
    line_ids = fields.One2many('account.loan.disbursement.wizard.line', 'wizard_id', string='Descuentos del banco')
    total_discounts = fields.Monetary(string='Total descuentos', compute='_compute_amounts')
    net_amount = fields.Monetary(string='Valor neto a recibir', compute='_compute_amounts')

    @api.depends('loan_id')
    def _compute_from_loan(self):
        for wizard in self:
            wizard.date = wizard.loan_id.disbursement_date or wizard.loan_id.date or fields.Date.context_today(wizard)
            wizard.journal_id = wizard.loan_id.disbursement_journal_id

    @api.depends('line_ids.amount', 'amount_borrowed')
    def _compute_amounts(self):
        for wizard in self:
            wizard.total_discounts = sum(wizard.line_ids.mapped('amount'))
            wizard.net_amount = wizard.amount_borrowed - wizard.total_discounts

    def _get_receipt_account(self):
        """Cuenta de recibos pendientes del diario (la que se concilia con el extracto)."""
        self.ensure_one()
        journal = self.journal_id
        account = journal._get_journal_inbound_outstanding_payment_accounts()[:1]
        if not account:
            # Sin cuenta de recibos pendientes, el ingreso va directo al banco.
            account = journal.default_account_id
        if not account:
            raise UserError(_(
                "El diario %s no tiene cuenta de recibos pendientes configurada.", journal.display_name))
        return account

    def action_post(self):
        self.ensure_one()
        loan = self.loan_id
        currency = self.currency_id
        if loan.is_disbursed:
            raise UserError(_("El desembolso ya fue causado."))
        loan._check_co_accounts()
        if self.line_ids.filtered(lambda l: currency.compare_amounts(l.amount, 0) <= 0):
            raise UserError(_("Los descuentos deben tener un valor mayor que cero."))
        if currency.compare_amounts(self.net_amount, 0) <= 0:
            raise UserError(_("El valor neto a recibir debe ser mayor que cero."))
        partner = loan.partner_id
        label = f"{loan.name} - {_('Desembolso')}"
        line_vals = [Command.create({
            'account_id': self._get_receipt_account().id,
            'partner_id': partner.id,
            'name': label,
            'debit': self.net_amount,
        })]
        for line in self.line_ids:
            line_vals.append(Command.create({
                'account_id': line.account_id.id,
                'partner_id': partner.id,
                'name': f"{label} - {line.name}",
                'debit': line.amount,
            }))
        line_vals.append(Command.create({
            'account_id': loan._get_principal_account().id,
            'partner_id': partner.id,
            'name': f"{label} - {_('Obligación financiera')}",
            'credit': loan.amount_borrowed,
        }))
        move = self.env['account.move'].create({
            'company_id': loan.company_id.id,
            'move_type': 'entry',
            'journal_id': self.journal_id.id,
            'date': self.date,
            'partner_id': partner.id,
            'ref': label,
            'co_loan_id': loan.id,
            'loan_move_kind': 'disbursement',
            'line_ids': line_vals,
        })
        move.action_post()
        loan.write({
            'disbursement_move_id': move.id,
            'disbursement_date': self.date,
            'disbursement_journal_id': self.journal_id.id,
        })
        loan.message_post(body=_(
            "Desembolso causado: neto %(net)s, descuentos %(disc)s. %(move)s",
            net=currency.format(self.net_amount), disc=currency.format(self.total_discounts),
            move=move._get_html_link()))
        return {'type': 'ir.actions.act_window_close'}


class AccountLoanDisbursementWizardLine(models.TransientModel):
    _name = 'account.loan.disbursement.wizard.line'
    _description = 'Descuento del desembolso de préstamo'

    wizard_id = fields.Many2one('account.loan.disbursement.wizard', required=True, ondelete='cascade')
    company_id = fields.Many2one(related='wizard_id.company_id')
    currency_id = fields.Many2one('res.currency', compute='_compute_currency_id')
    charge_type_id = fields.Many2one(
        'account.loan.charge.type', string='Concepto',
        domain="[('apply_on', 'in', ('disbursement', 'both')), ('company_id', '=', company_id)]")
    account_id = fields.Many2one(
        'account.account', string='Cuenta', required=True, check_company=True,
        compute='_compute_from_charge_type', store=True, readonly=False, precompute=True)
    name = fields.Char(string='Etiqueta', required=True, compute='_compute_from_charge_type', store=True, readonly=False, precompute=True)
    amount = fields.Monetary(
        string='Valor (IVA incluido)', compute='_compute_from_charge_type', store=True, readonly=False, precompute=True)

    @api.depends('wizard_id.currency_id', 'company_id')
    def _compute_currency_id(self):
        # En el onchange de una línea nueva el préstamo del asistente puede no
        # venir cargado: se usa la moneda de la compañía como respaldo.
        for line in self:
            line.currency_id = (
                line.wizard_id.currency_id
                or line.company_id.currency_id
                or line.charge_type_id.company_id.currency_id
                or self.env.company.currency_id
            )

    @api.depends('charge_type_id')
    def _compute_from_charge_type(self):
        for line in self:
            ctype = line.charge_type_id
            if not ctype:
                continue
            line.account_id = ctype.account_id
            line.name = ctype.name
            if ctype.amount_type == 'fixed':
                vat = ctype.fixed_amount * ctype.vat_percent / 100.0 if ctype.has_vat else 0.0
                line.amount = line.currency_id.round(ctype.fixed_amount + vat)
