# -*- coding: utf-8 -*-
from odoo import _, api, Command, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_date

PAYMENT_MOVE_KINDS = ('installment', 'prepayment', 'settlement')


class AccountLoanLine(models.Model):
    _inherit = 'account.loan.line'

    line_type = fields.Selection(
        [('installment', 'Cuota'), ('prepayment', 'Abono extraordinario'), ('settlement', 'Liquidación anticipada')],
        string='Tipo de línea', default='installment', required=True)
    is_historical = fields.Boolean(
        string='Cuota histórica', help='Cuota anterior a la migración del crédito: no genera asiento.')
    charge_ids = fields.One2many('account.loan.line.charge', 'line_id', string='Conceptos')
    charges_amount = fields.Monetary(string='Otros cobros', compute='_compute_charges_amount', store=True)
    vat_amount = fields.Monetary(
        string='IVA', compute='_compute_vat_amount', store=True, readonly=False,
        help='IVA de los conceptos que generan IVA. Se calcula solo, pero se puede editar.')
    total_amount = fields.Monetary(string='Total cuota', compute='_compute_total_amount', store=True)
    payment_move_id = fields.Many2one(
        'account.move', string='Asiento de la cuota', compute='_compute_is_payment_move_posted')

    @api.depends('loan_id.line_ids', 'loan_id.line_ids.line_type', 'date', 'line_type')
    def _compute_sequence(self):
        # Solo se numeran las cuotas; los abonos y liquidaciones no corren la numeración.
        for line in self:
            if line.line_type != 'installment':
                line.sequence = 0
                continue
            line.sequence = len(line.loan_id.line_ids.filtered(
                lambda l: l.line_type == 'installment' and line.date and l.date
                and (l.date, l.id or 0) <= (line.date, line.id or 0)))

    @api.depends('charge_ids.amount')
    def _compute_charges_amount(self):
        for line in self:
            line.charges_amount = sum(line.charge_ids.mapped('amount'))

    @api.depends('charge_ids.amount', 'charge_ids.loan_charge_id.has_vat', 'charge_ids.loan_charge_id.vat_percent')
    def _compute_vat_amount(self):
        for line in self:
            vat = sum(
                lc.amount * lc.loan_charge_id.vat_percent / 100.0
                for lc in line.charge_ids if lc.loan_charge_id.has_vat
            )
            line.vat_amount = line.currency_id.round(vat) if line.currency_id else vat

    @api.depends('principal', 'interest', 'charges_amount', 'vat_amount')
    def _compute_total_amount(self):
        for line in self:
            line.total_amount = line.principal + line.interest + line.charges_amount + line.vat_amount

    @api.depends('generated_move_ids.state', 'generated_move_ids.reversal_move_ids')
    def _compute_is_payment_move_posted(self):
        # Un asiento revertido deja la cuota pendiente de nuevo.
        for line in self:
            moves = line.generated_move_ids.filtered(
                lambda m: m.is_loan_payment_move and m.state == 'posted' and not m.reversal_move_ids)
            line.is_payment_move_posted = bool(moves)
            line.payment_move_id = moves[:1]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _is_editable(self):
        self.ensure_one()
        return (
            self.line_type == 'installment'
            and not self.is_historical
            and not self.is_payment_move_posted
            and self.loan_id.state in ('draft', 'running')
        )

    def _get_label(self):
        self.ensure_one()
        if self.line_type == 'prepayment':
            kind = _('Abono extraordinario')
        elif self.line_type == 'settlement':
            kind = _('Liquidación anticipada')
        else:
            kind = _('Cuota %s', self.sequence)
        return f"{self.loan_id.name} - {kind} {format_date(self.env, self.date, date_format='MM/y')}"

    def _get_charge_amounts_with_vat(self):
        """[(loan_charge, valor + IVA prorrateado)] de los conceptos con valor."""
        self.ensure_one()
        currency = self.currency_id
        charges = self.charge_ids.filtered(lambda lc: not currency.is_zero(lc.amount))
        taxable = charges.filtered(lambda lc: lc.loan_charge_id.has_vat and lc.loan_charge_id.vat_percent)
        if not currency.is_zero(self.vat_amount) and not taxable:
            raise UserError(_(
                "La cuota %s tiene IVA pero ningún concepto con valor genera IVA.", self.sequence))
        base = sum(lc.amount * lc.loan_charge_id.vat_percent for lc in taxable)
        result = []
        vat_left = self.vat_amount
        for lc in charges:
            amount = lc.amount
            if lc in taxable:
                if lc == taxable[-1]:
                    share = vat_left
                else:
                    share = currency.round(self.vat_amount * lc.amount * lc.loan_charge_id.vat_percent / base)
                vat_left -= share
                amount += share
            result.append((lc.loan_charge_id, currency.round(amount)))
        return result

    # ------------------------------------------------------------------
    # Causación
    # ------------------------------------------------------------------
    def action_open_post_wizard(self):
        self.ensure_one()
        self._check_can_post()
        return {
            'name': _('Causar cuota %s', self.sequence),
            'type': 'ir.actions.act_window',
            'res_model': 'account.loan.installment.post.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_line_id': self.id},
        }

    def _check_can_post(self):
        self.ensure_one()
        loan = self.loan_id
        if loan.state != 'running':
            raise UserError(_("Solo se pueden causar cuotas de préstamos En proceso."))
        if not self._is_editable():
            raise UserError(_("La cuota %s ya está causada o no se puede causar.", self.sequence))
        if not loan.is_migrated and not loan.is_disbursed:
            raise UserError(_("Primero debe causar el desembolso del préstamo con el botón «Causar desembolso»."))
        loan._check_co_accounts()

    def _post_installment(self, accounting_date):
        """Crea y publica el asiento de la cuota."""
        self.ensure_one()
        self._check_can_post()
        loan = self.loan_id
        currency = self.currency_id
        label = self._get_label()
        partner = loan.partner_id
        line_vals = []

        def add(account, debit, credit, name, **extra):
            if currency.is_zero(debit) and currency.is_zero(credit):
                return
            line_vals.append(Command.create({
                'account_id': account.id,
                'partner_id': partner.id,
                'name': name,
                'debit': debit,
                'credit': credit,
                **extra,
            }))

        add(loan._get_principal_account(), self.principal, 0.0, f"{label} - {_('Capital')}")
        add(loan.expense_account_id, self.interest, 0.0, f"{label} - {_('Intereses')}")
        charges_total = 0.0
        for loan_charge, amount in self._get_charge_amounts_with_vat():
            charges_total += amount
            add(loan_charge.account_id, amount, 0.0, f"{label} - {loan_charge.name}")
        total = currency.round(self.principal + self.interest + charges_total)
        if currency.is_zero(total):
            raise UserError(_("La cuota %s no tiene valores para causar.", self.sequence))
        add(loan.bank_payable_account_id, 0.0, total, f"{label} - {_('Por pagar')} {partner.name}",
            date_maturity=self.date)

        move = self.env['account.move'].create({
            'company_id': loan.company_id.id,
            'move_type': 'entry',
            'journal_id': loan.journal_id.id,
            'date': accounting_date,
            'partner_id': partner.id,
            'ref': label,
            'generating_loan_line_id': self.id,
            'is_loan_payment_move': True,
            'loan_move_kind': 'installment',
            'co_loan_id': loan.id,
            'line_ids': line_vals,
        })
        move.action_post()
        loan.message_post(body=_(
            "Cuota %(seq)s causada por %(amount)s: %(move)s",
            seq=self.sequence, amount=currency.format(total), move=move._get_html_link()))
        return move

    def action_open_payment_move(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.payment_move_id.id,
            'views': [(False, 'form')],
        }
