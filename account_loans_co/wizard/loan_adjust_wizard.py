# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, Command, fields, models
from odoo.exceptions import UserError
from odoo.tools.misc import format_date

from ..lib import amortization


class AccountLoanAdjustWizard(models.TransientModel):
    _name = 'account.loan.adjust.wizard'
    _description = 'Ajustar amortización de préstamo'

    loan_id = fields.Many2one('account.loan', string='Préstamo', required=True, readonly=True)
    company_id = fields.Many2one(related='loan_id.company_id')
    currency_id = fields.Many2one(related='loan_id.currency_id')
    partner_id = fields.Many2one(related='loan_id.partner_id', string='Entidad financiera')
    adjust_type = fields.Selection(
        [
            ('prepayment', 'Abono extraordinario'),
            ('settlement', 'Liquidación anticipada'),
            ('restructuring', 'Reestructuración o refinanciación'),
        ],
        string='Tipo de ajuste', required=True, default='prepayment')
    date = fields.Date(string='Fecha', required=True, default=fields.Date.context_today)
    outstanding_balance = fields.Monetary(string='Saldo actual', compute='_compute_outstanding_balance')
    pending_count = fields.Integer(string='Cuotas pendientes', compute='_compute_outstanding_balance')
    current_payment = fields.Monetary(string='Valor de la cuota actual', compute='_compute_outstanding_balance')

    # Abono
    amount = fields.Monetary(string='Valor del abono')
    prepayment_mode = fields.Selection(
        [('reduce_term', 'Reducir plazo'), ('reduce_installment', 'Reducir cuota')],
        string='Modalidad', default='reduce_term')

    # Liquidación
    interest_amount = fields.Monetary(
        string='Intereses causados', compute='_compute_interest_amount', store=True, readonly=False,
        help='Intereses desde el último vencimiento hasta la fecha de liquidación (base 30/360). Editable.')
    penalty_amount = fields.Monetary(string='Penalidad / comisión por prepago')
    penalty_account_id = fields.Many2one(
        'account.account', string='Cuenta de la penalidad', check_company=True)
    counterpart_account_id = fields.Many2one(
        'account.account', string='Cuenta contrapartida', check_company=True,
        compute='_compute_counterpart_account', store=True, readonly=False,
        help='Por defecto la cuenta por pagar al banco. Si otro banco compra la cartera, '
             'use la obligación con el nuevo banco.')
    counterpart_partner_id = fields.Many2one(
        'res.partner', string='Tercero contrapartida',
        compute='_compute_counterpart_partner', store=True, readonly=False)
    settlement_total = fields.Monetary(string='Total a pagar', compute='_compute_settlement_total')

    # Reestructuración
    first_date = fields.Date(
        string='Aplica desde (primera cuota nueva)',
        compute='_compute_first_date', store=True, readonly=False)
    balance_to_refinance = fields.Monetary(
        string='Saldo a refinanciar', compute='_compute_balance_to_refinance', store=True, readonly=False)
    new_term = fields.Integer(
        string='Nuevo número de cuotas pendientes', compute='_compute_new_term',
        store=True, readonly=False)
    capitalization_account_id = fields.Many2one(
        'account.account', string='Cuenta para la diferencia', check_company=True,
        compute='_compute_capitalization_account', store=True, readonly=False,
        help='Cuenta débito si el saldo refinanciado es mayor que el actual (p. ej. intereses vencidos).')

    preview = fields.Html(string='Vista previa', compute='_compute_preview', sanitize=False)

    # ------------------------------------------------------------------
    # Computes
    # ------------------------------------------------------------------
    def _pending_lines(self):
        return self.loan_id._sorted_lines().filtered(lambda l: l._is_editable())

    @api.depends('loan_id')
    def _compute_outstanding_balance(self):
        for wizard in self:
            loan = wizard.loan_id
            fixed = loan.line_ids.filtered(lambda l: not l._is_editable())
            wizard.outstanding_balance = loan.currency_id.round(loan.amount_borrowed - sum(fixed.mapped('principal')))
            pending = wizard._pending_lines()
            wizard.pending_count = len(pending)
            wizard.current_payment = pending[:1].payment

    @api.depends('loan_id', 'date', 'adjust_type')
    def _compute_interest_amount(self):
        for wizard in self:
            loan = wizard.loan_id
            last = loan.line_ids.filtered(lambda l: not l._is_editable() and l.date <= wizard.date)
            last_date = max(last.mapped('date')) if last else loan._get_start_date()
            wizard.interest_amount = loan.currency_id.round(amortization.period_interest(
                wizard.outstanding_balance, loan.annual_rate, last_date, wizard.date))

    # Un compute por campo: si se pasa uno al crear, los demás igual se calculan.
    @api.depends('loan_id')
    def _compute_counterpart_account(self):
        for wizard in self:
            wizard.counterpart_account_id = wizard.loan_id.bank_payable_account_id

    @api.depends('loan_id')
    def _compute_counterpart_partner(self):
        for wizard in self:
            wizard.counterpart_partner_id = wizard.loan_id.partner_id

    @api.depends('loan_id')
    def _compute_capitalization_account(self):
        for wizard in self:
            wizard.capitalization_account_id = wizard.loan_id.expense_account_id

    @api.depends('outstanding_balance', 'interest_amount', 'penalty_amount')
    def _compute_settlement_total(self):
        for wizard in self:
            wizard.settlement_total = wizard.outstanding_balance + wizard.interest_amount + wizard.penalty_amount

    @api.depends('loan_id')
    def _compute_first_date(self):
        for wizard in self:
            wizard.first_date = wizard._pending_lines()[:1].date

    @api.depends('loan_id')
    def _compute_balance_to_refinance(self):
        for wizard in self:
            wizard.balance_to_refinance = wizard.outstanding_balance

    @api.depends('loan_id')
    def _compute_new_term(self):
        for wizard in self:
            wizard.new_term = len(wizard._pending_lines())

    @api.depends('adjust_type', 'date', 'amount', 'prepayment_mode', 'interest_amount', 'penalty_amount',
                 'first_date', 'balance_to_refinance', 'new_term')
    def _compute_preview(self):
        for wizard in self:
            wizard.preview = wizard._get_preview_html()

    def _get_preview_html(self):
        self.ensure_one()
        loan = self.loan_id
        fmt = self.currency_id.format
        rate = loan.annual_rate
        rows = []
        if self.adjust_type == 'prepayment':
            new_balance = self.outstanding_balance - (self.amount or 0.0)
            if self.prepayment_mode == 'reduce_term':
                new_count = amortization.periods_for_payment(new_balance, rate, self.current_payment)
                new_payment = self.current_payment
            else:
                new_count = self.pending_count
                new_payment = amortization.annuity(new_balance, rate, self.pending_count)
            rows = [
                (_('Saldo'), fmt(self.outstanding_balance), fmt(new_balance)),
                (_('Cuotas pendientes'), self.pending_count, _('%s aprox.', new_count)),
                (_('Valor de la cuota'), fmt(self.current_payment), _('%s aprox.', fmt(new_payment))),
            ]
        elif self.adjust_type == 'settlement':
            rows = [
                (_('Saldo de capital'), fmt(self.outstanding_balance), fmt(0)),
                (_('Intereses causados'), '', fmt(self.interest_amount)),
                (_('Penalidad'), '', fmt(self.penalty_amount)),
                (_('Total a pagar'), '', fmt(self.settlement_total)),
                (_('Cuotas pendientes'), self.pending_count, 0),
            ]
        elif self.new_term > 0 and self.first_date:
            new_payment = amortization.annuity(self.balance_to_refinance, rate, self.new_term)
            last_date = self.first_date + relativedelta(months=self.new_term - 1)
            pending = self._pending_lines()
            rows = [
                (_('Saldo a refinanciar'), fmt(self.outstanding_balance), fmt(self.balance_to_refinance)),
                (_('Cuotas pendientes'), self.pending_count, self.new_term),
                (_('Valor de la cuota'), fmt(self.current_payment), _('%s aprox.', fmt(new_payment))),
                (_('Última cuota'), format_date(self.env, pending[-1:].date) if pending else '',
                 format_date(self.env, last_date)),
            ]
        if not rows:
            return False
        body = ''.join(f"<tr><td>{r[0]}</td><td class='text-end'>{r[1]}</td><td class='text-end'>{r[2]}</td></tr>" for r in rows)
        return (f"<table class='table table-sm'><thead><tr><th>{_('Concepto')}</th>"
                f"<th class='text-end'>{_('Antes')}</th><th class='text-end'>{_('Después')}</th></tr></thead>"
                f"<tbody>{body}</tbody></table>")

    # ------------------------------------------------------------------
    # Acciones
    # ------------------------------------------------------------------
    def _check_no_overdue(self, date, strict=False):
        """No puede haber cuotas sin causar antes de la fecha del ajuste."""
        overdue = self._pending_lines().filtered(lambda l: l.date < date if strict else l.date <= date)
        if overdue:
            raise UserError(_(
                "Hay cuotas sin causar con vencimiento anterior a la fecha del ajuste (cuota %s). "
                "Cáusalas primero o cambie la fecha.", overdue[0].sequence))

    def _create_move(self, kind, line_vals, ref, line=None, date=None):
        loan = self.loan_id
        move = self.env['account.move'].create({
            'company_id': loan.company_id.id,
            'move_type': 'entry',
            'journal_id': loan.journal_id.id,
            'date': date or self.date,
            'partner_id': loan.partner_id.id,
            'ref': ref,
            'co_loan_id': loan.id,
            'loan_move_kind': kind,
            'generating_loan_line_id': line.id if line else False,
            'is_loan_payment_move': bool(line),
            'line_ids': [Command.create(v) for v in line_vals],
        })
        move.action_post()
        return move

    def action_apply(self):
        self.ensure_one()
        loan = self.loan_id
        if loan.state != 'running':
            raise UserError(_("Solo se puede ajustar la amortización de un préstamo En proceso."))
        loan._check_co_accounts()
        method = getattr(self, f'_apply_{self.adjust_type}')
        method()
        return {'type': 'ir.actions.act_window_close'}

    def _apply_prepayment(self):
        loan = self.loan_id
        currency = self.currency_id
        if currency.compare_amounts(self.amount, 0) <= 0:
            raise UserError(_("Indique el valor del abono."))
        if currency.compare_amounts(self.amount, self.outstanding_balance) >= 0:
            raise UserError(_("El abono es igual o mayor que el saldo: use la liquidación anticipada."))
        self._check_no_overdue(self.date)
        payment_before = self.current_payment
        count_before = self.pending_count
        line = self.env['account.loan.line'].create({
            'loan_id': loan.id,
            'date': self.date,
            'principal': self.amount,
            'interest': 0.0,
            'line_type': 'prepayment',
        })
        partner = loan.partner_id
        ref = line._get_label()
        move = self._create_move('prepayment', [
            {'account_id': loan._get_principal_account().id, 'partner_id': partner.id, 'name': ref, 'debit': self.amount},
            {'account_id': loan.bank_payable_account_id.id, 'partner_id': partner.id, 'name': ref,
             'credit': self.amount, 'date_maturity': self.date},
        ], ref, line=line)
        next_line = self._pending_lines()[:1]
        if self.prepayment_mode == 'reduce_term':
            loan._recalculate_from(next_line, payment=payment_before)
        else:
            loan._recalculate_from(next_line)
        loan._regenerate_reclassifications()
        pending = self._pending_lines()
        loan.message_post(body=_(
            "Ajuste de amortización - Abono extraordinario de %(amount)s el %(date)s (%(mode)s). "
            "Cuotas pendientes: %(before)s → %(after)s. Cuota: %(pb)s → %(pa)s. %(move)s",
            amount=currency.format(self.amount), date=format_date(self.env, self.date),
            mode=dict(self._fields['prepayment_mode'].selection)[self.prepayment_mode],
            before=count_before, after=len(pending),
            pb=currency.format(payment_before), pa=currency.format(pending[:1].payment),
            move=move._get_html_link()))

    def _apply_settlement(self):
        loan = self.loan_id
        currency = self.currency_id
        self._check_no_overdue(self.date)
        if not self.counterpart_account_id:
            raise UserError(_("Indique la cuenta contrapartida."))
        if not currency.is_zero(self.penalty_amount) and not self.penalty_account_id:
            raise UserError(_("Indique la cuenta de la penalidad."))
        # Se capturan los valores antes de tocar el plan (los computes no almacenados cambian).
        balance = self.outstanding_balance
        interest = self.interest_amount
        penalty = self.penalty_amount
        total = currency.round(balance + interest + penalty)
        # Porción de corto plazo según los asientos publicados del préstamo a la fecha.
        moves = loan._get_all_moves().filtered(lambda m: m.state == 'posted' and m.date <= self.date)
        short_term = -sum(moves.line_ids.filtered(
            lambda l: l.account_id == loan.short_term_account_id).mapped('balance'))
        short_term = currency.round(min(max(short_term, 0.0), balance))
        if loan.no_reclassification:
            short_term = balance  # sin reclasificación todo el saldo está en corto plazo
        long_term = currency.round(balance - short_term)
        pending = self._pending_lines()
        count_before = len(pending)
        loan._unlink_lines(pending)
        # Reclasificaciones futuras sin publicar (cuyo original tampoco está publicado).
        loan.co_move_ids.filtered(
            lambda m: m.loan_move_kind == 'reclassification' and m.state == 'draft'
            and m.date > self.date and not (m.reversed_entry_id and m.reversed_entry_id.state == 'posted')
        ).unlink()
        line = self.env['account.loan.line'].create({
            'loan_id': loan.id,
            'date': self.date,
            'principal': balance,
            'interest': interest,
            'line_type': 'settlement',
        })
        partner = loan.partner_id
        ref = line._get_label()
        vals = [
            {'account_id': loan.long_term_account_id.id, 'partner_id': partner.id,
             'name': f"{ref} - {_('Largo plazo')}", 'debit': long_term},
            {'account_id': loan.short_term_account_id.id, 'partner_id': partner.id,
             'name': f"{ref} - {_('Corto plazo')}", 'debit': short_term},
            {'account_id': loan.expense_account_id.id, 'partner_id': partner.id,
             'name': f"{ref} - {_('Intereses')}", 'debit': interest},
        ]
        if not currency.is_zero(penalty):
            vals.append({'account_id': self.penalty_account_id.id, 'partner_id': partner.id,
                         'name': f"{ref} - {_('Penalidad')}", 'debit': penalty})
        vals.append({'account_id': self.counterpart_account_id.id,
                     'partner_id': (self.counterpart_partner_id or partner).id,
                     'name': ref, 'credit': total, 'date_maturity': self.date})
        vals = [v for v in vals if not currency.is_zero(v.get('debit', 0.0) + v.get('credit', 0.0))]
        move = self._create_move('settlement', vals, ref, line=line)
        loan._sync_totals()
        loan.state = 'closed'
        loan.message_post(body=_(
            "Ajuste de amortización - Liquidación anticipada el %(date)s: capital %(balance)s, intereses "
            "%(interest)s, total %(total)s. Se eliminaron %(count)s cuotas pendientes. %(move)s",
            date=format_date(self.env, self.date), balance=currency.format(balance),
            interest=currency.format(interest), total=currency.format(total),
            count=count_before, move=move._get_html_link()))

    def _apply_restructuring(self):
        loan = self.loan_id
        currency = self.currency_id
        if not self.first_date:
            raise UserError(_("Indique la fecha de la primera cuota nueva."))
        if self.new_term <= 0:
            raise UserError(_("El nuevo número de cuotas debe ser mayor que cero."))
        self._check_no_overdue(self.first_date, strict=True)
        payment_before = self.current_payment
        count_before = self.pending_count
        balance_before = self.outstanding_balance
        diff = currency.round(self.balance_to_refinance - balance_before)
        if currency.compare_amounts(diff, 0) < 0:
            raise UserError(_("El saldo a refinanciar no puede ser menor que el saldo actual."))
        if not currency.is_zero(diff) and not self.capitalization_account_id:
            raise UserError(_("Indique la cuenta para la diferencia."))
        loan._unlink_lines(self._pending_lines())
        move = self.env['account.move']
        if not currency.is_zero(diff):
            partner = loan.partner_id
            ref = f"{loan.name} - {_('Reestructuración')} {format_date(self.env, self.first_date)}"
            move = self._create_move('restructuring', [
                {'account_id': self.capitalization_account_id.id, 'partner_id': partner.id,
                 'name': ref, 'debit': diff},
                {'account_id': loan._get_principal_account().id, 'partner_id': partner.id,
                 'name': ref, 'credit': diff},
            ], ref, date=self.first_date)
            loan.amount_borrowed = currency.round(loan.amount_borrowed + diff)
        payment_day = loan._get_payment_day()
        dates = [self.first_date] + [
            amortization.clamp_day(self.first_date + relativedelta(months=i), payment_day)
            for i in range(1, self.new_term)
        ]
        new_lines = loan._create_schedule_lines([{'date': d, 'principal': 0.0, 'interest': 0.0} for d in dates])
        loan._recalculate_from(new_lines.sorted('date')[:1])
        loan._regenerate_reclassifications()
        pending = self._pending_lines()
        loan.message_post(body=_(
            "Ajuste de amortización - Reestructuración desde %(date)s. Saldo %(b1)s → %(b2)s. "
            "Cuotas pendientes: %(c1)s → %(c2)s. Cuota: %(p1)s → %(p2)s. %(move)s",
            date=format_date(self.env, self.first_date), b1=currency.format(balance_before),
            b2=currency.format(self.balance_to_refinance), c1=count_before, c2=len(pending),
            p1=currency.format(payment_before), p2=currency.format(pending[:1].payment),
            move=move._get_html_link() if move else ''))
