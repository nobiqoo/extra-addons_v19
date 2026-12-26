# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, Command, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_compare
from odoo.tools.sql import column_exists
from odoo.tools.misc import format_date

from ..lib import amortization

EDITABLE_TABLE_FIELDS = ('date', 'principal', 'interest', 'vat_amount')


class AccountLoan(models.Model):
    _inherit = 'account.loan'

    partner_id = fields.Many2one(
        'res.partner', string='Entidad financiera', tracking=True, index=True,
        help='Banco o entidad que otorga el crédito. Va como tercero en todos los asientos del préstamo.')
    annual_rate = fields.Float(
        string='Tasa nominal anual (%)', digits=(12, 6), tracking=True,
        help='Tasa sugerida para calcular y recalcular el plan. Base 30/360.')
    payment_day = fields.Integer(
        string='Día de pago', tracking=True,
        help='Día del mes en que vencen las cuotas. Por defecto, el día del desembolso.')
    disbursement_date = fields.Date(string='Fecha de desembolso', tracking=True)
    disbursement_journal_id = fields.Many2one(
        'account.journal', string='Diario de banco', check_company=True,
        domain="[('type', '=', 'bank')]", help='Diario de banco que recibe el dinero del desembolso.')
    disbursement_move_id = fields.Many2one('account.move', string='Asiento de desembolso', readonly=True, copy=False)
    is_disbursed = fields.Boolean(string='Desembolso causado', compute='_compute_is_disbursed')
    bank_payable_account_id = fields.Many2one(
        'account.account', string='Cuenta por pagar al banco', tracking=True, check_company=True,
        domain="[('account_type', '=', 'liability_payable')]",
        help='Cuenta que recibe el total de cada cuota causada, a nombre de la entidad financiera.')
    no_reclassification = fields.Boolean(
        string='Desactivar reclasificación LP - CP', default=True, tracking=True,
        help='Activo: la obligación se lleva solo en la cuenta de corto plazo; no se usa la cuenta de '
             'largo plazo ni se generan los asientos de reclasificación y sus reversas.\n'
             'Inactivo: funciona como Odoo estándar (reclasificación automática de largo a corto plazo).')
    charge_ids = fields.One2many('account.loan.charge', 'loan_id', string='Conceptos de este crédito')
    co_move_ids = fields.One2many('account.move', 'co_loan_id', string='Asientos del préstamo')

    # Migración
    is_migrated = fields.Boolean(string='Crédito migrado', tracking=True)
    migration_balance = fields.Monetary(
        string='Saldo a la fecha de migración', tracking=True,
        help='Saldo de capital certificado por el banco. Debe coincidir con el saldo inicial de la obligación.')
    migration_first_installment = fields.Integer(
        string='Primera cuota pendiente', default=1, tracking=True,
        help='Número de la primera cuota que se contabiliza en Odoo (p. ej. 4 de 24).')

    def _auto_init(self):
        # Los préstamos que ya existían conservan la reclasificación estándar.
        is_new_column = not column_exists(self.env.cr, self._table, 'no_reclassification')
        res = super()._auto_init()
        if is_new_column:
            self.env.cr.execute(f"UPDATE {self._table} SET no_reclassification = false")
        return res

    @api.depends('disbursement_move_id.state', 'disbursement_move_id.reversal_move_ids')
    def _compute_is_disbursed(self):
        for loan in self:
            move = loan.disbursement_move_id
            loan.is_disbursed = bool(move) and move.state == 'posted' and not move.reversal_move_ids

    @api.depends('line_ids.generated_move_ids', 'co_move_ids.state')
    def _compute_nb_posted_entries(self):
        for loan in self:
            loan.nb_posted_entries = len(loan._get_all_moves().filtered(lambda m: m.state == 'posted'))

    @api.constrains('payment_day')
    def _check_payment_day(self):
        for loan in self:
            if loan.payment_day and not 1 <= loan.payment_day <= 31:
                raise ValidationError(_("El día de pago debe estar entre 1 y 31."))

    @api.onchange('disbursement_date')
    def _onchange_disbursement_date(self):
        if self.disbursement_date:
            if not self.payment_day:
                self.payment_day = self.disbursement_date.day
            if not self.date and self.state == 'draft':
                self.date = self.disbursement_date

    @api.onchange('date')
    def _onchange_date_co(self):
        if self.date and not self.disbursement_date:
            self.disbursement_date = self.date
        if self.date and not self.payment_day:
            self.payment_day = self.date.day

    def write(self, vals):
        old_partners = {loan.id: loan.partner_id for loan in self} if 'partner_id' in vals else {}
        res = super().write(vals)
        if 'interest' in vals and not self.env.context.get('loan_co_sync_totals'):
            # El usuario cambió el total de intereses: se ajusta la tasa y se recalcula el plan.
            for loan in self.filtered(lambda l: l.state == 'draft' and l.line_ids):
                loan._fit_rate_to_interest(vals['interest'])
        if 'partner_id' in vals:
            # Solo cambia el tercero de los asientos no publicados.
            for loan in self:
                drafts = loan._get_all_moves().filtered(lambda m: m.state == 'draft')
                if drafts and loan.partner_id != old_partners[loan.id]:
                    drafts.write({'partner_id': loan.partner_id.id})
                    drafts.line_ids.write({'partner_id': loan.partner_id.id})
        return res

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _get_all_moves(self):
        self.ensure_one()
        return self.line_ids.generated_move_ids | self.co_move_ids

    def _get_start_date(self):
        self.ensure_one()
        return self.disbursement_date or self.date

    def _get_payment_day(self):
        self.ensure_one()
        return self.payment_day or (self._get_start_date() and self._get_start_date().day) or 31

    def _round(self, amount):
        return self.currency_id.round(amount)

    def _get_principal_account(self):
        """Cuenta donde se lleva la obligación (capital) del préstamo."""
        self.ensure_one()
        return self.short_term_account_id if self.no_reclassification else self.long_term_account_id

    def _check_co_accounts(self):
        for loan in self:
            if not loan.partner_id:
                raise UserError(_("Seleccione la entidad financiera del préstamo."))
            if not loan.bank_payable_account_id:
                raise UserError(_("Configure la cuenta por pagar al banco en la pestaña Ajustes para préstamos."))
            if (not loan.no_reclassification and not loan.long_term_account_id) \
                    or not loan.short_term_account_id or not loan.expense_account_id:
                raise UserError(_("The loan accounts should be set."))
            if not loan.journal_id:
                raise UserError(_("The loan journal should be set."))

    def _sorted_lines(self):
        self.ensure_one()
        return self.line_ids.sorted(lambda l: (l.date, l.id))

    def _get_balance_at(self, date, posted_only=True):
        """Saldo de capital después de las líneas con fecha <= ``date``."""
        self.ensure_one()
        lines = self.line_ids.filtered(
            lambda l: l.date <= date and (not posted_only or l.is_payment_move_posted or l.is_historical))
        return self._round(self.amount_borrowed - sum(lines.mapped('principal')))

    def _unlink_lines(self, lines):
        """Elimina líneas no causadas con sus asientos en borrador."""
        if lines.filtered('is_payment_move_posted'):
            raise UserError(_("No se pueden eliminar cuotas causadas."))
        moves = lines.generated_move_ids
        if moves.filtered(lambda m: m.state == 'posted'):
            # Reclasificaciones ya publicadas se conservan desvinculadas.
            moves.filtered(lambda m: m.state == 'posted').generating_loan_line_id = False
        moves.filtered(lambda m: m.state != 'posted').unlink()
        lines.unlink()

    def _sync_totals(self):
        """Ajusta intereses y duración de la cabecera a lo que dice el plan."""
        for loan in self:
            installments = loan.line_ids.filtered(lambda l: l.line_type == 'installment')
            loan.with_context(tracking_disable=True, loan_co_sync_totals=True).write({
                'interest': sum(loan.line_ids.mapped('interest')),
                'duration': len(installments),
            })

    def _create_schedule_lines(self, schedule, **extra):
        self.ensure_one()
        lines = self.env['account.loan.line'].create([
            {'loan_id': self.id, 'date': v['date'], 'principal': v['principal'], 'interest': v['interest'], **extra}
            for v in schedule
        ])
        self.charge_ids._fill_fixed_amounts()
        return lines

    # ------------------------------------------------------------------
    # Plan de amortización
    # ------------------------------------------------------------------
    def action_co_compute_schedule(self):
        """Calcula el plan sugerido (o el de un crédito migrado)."""
        for loan in self:
            if loan.state != 'draft':
                raise UserError(_("El plan solo se puede calcular en Borrador."))
            start = loan._get_start_date()
            if not start or not loan.amount_borrowed or not loan.duration:
                raise UserError(_("Indique la cantidad prestada, la fecha de desembolso y la duración."))
            if not loan.disbursement_date:
                loan.disbursement_date = start
            if not loan.payment_day:
                loan.payment_day = start.day
            loan.line_ids.unlink()
            dates = loan._get_schedule_dates()
            schedule = amortization.build_schedule(
                loan.amount_borrowed, loan.annual_rate, start, dates, round_fn=loan._round)
            if loan.is_migrated:
                loan._build_migrated_schedule(schedule)
            else:
                loan.skip_until_date = False
                loan._create_schedule_lines(schedule)
            loan._sync_totals()
            if self.env.context.get('loan_co_no_compute_log'):
                continue
            loan.message_post(body=_("Plan de amortización calculado: %(n)s cuotas, tasa %(rate)s%% anual.",
                                     n=loan.duration, rate=loan.annual_rate))
        return True

    def _get_schedule_dates(self):
        self.ensure_one()
        payment_day = self._get_payment_day()
        start = self._get_start_date()
        return amortization.due_dates(amortization.first_due_date(start, payment_day), payment_day, self.duration)

    def _projected_total_interest(self, annual_rate):
        """Total de intereses que daría «Calcular plan» con ``annual_rate`` (sin escribir nada)."""
        self.ensure_one()
        start = self._get_start_date()
        dates = self._get_schedule_dates()
        schedule = amortization.build_schedule(
            self.amount_borrowed, annual_rate, start, dates, round_fn=self._round)
        if not self.is_migrated:
            return sum(v['interest'] for v in schedule)
        first = self.migration_first_installment
        historical = schedule[:first - 1]
        pending = amortization.build_schedule(
            self.migration_balance, annual_rate, historical[-1]['date'] if historical else start,
            dates[first - 1:], round_fn=self._round)
        return sum(v['interest'] for v in historical + pending)

    def _fit_rate_to_interest(self, target):
        """Busca la tasa que da ``target`` de intereses totales y recalcula el plan."""
        self.ensure_one()
        currency = self.currency_id
        target = self._round(target)
        if currency.compare_amounts(target, 0) < 0:
            raise UserError(_("El total de intereses no puede ser negativo."))
        if not self._get_start_date() or not self.amount_borrowed or not self.duration:
            raise UserError(_("Indique la cantidad prestada, la fecha de desembolso y la duración."))
        old_rate = self.annual_rate
        low, high = 0.0, max(old_rate, 1.0)
        while self._projected_total_interest(high) < target:
            high *= 2
            if high > 1000:
                raise UserError(_("No hay una tasa razonable que genere %s de intereses.", currency.format(target)))
        for _i in range(60):
            mid = (low + high) / 2
            if self._projected_total_interest(mid) < target:
                low = mid
            else:
                high = mid
        new_rate = round((low + high) / 2, 6)
        self.with_context(tracking_disable=True).annual_rate = new_rate
        self.with_context(loan_co_no_compute_log=True).action_co_compute_schedule()
        # La última cuota absorbe el redondeo para que el total quede exacto.
        diff = self._round(target - sum(self.line_ids.mapped('interest')))
        last = self._sorted_lines()[-1:]
        if last and not currency.is_zero(diff):
            last.interest = self._round(last.interest + diff)
        self._sync_totals()
        self.message_post(body=_(
            "Intereses ajustados a %(interest)s: tasa %(old)s%% → %(new)s%% anual. Plan de amortización recalculado.",
            interest=currency.format(target), old=old_rate, new=new_rate))

    def _build_migrated_schedule(self, schedule):
        """Cuotas históricas (contrato original) + pendientes desde el saldo certificado."""
        self.ensure_one()
        first = self.migration_first_installment
        if first < 1 or first > len(schedule):
            raise UserError(_("La primera cuota pendiente debe estar entre 1 y %s.", len(schedule)))
        if self.currency_id.compare_amounts(self.migration_balance, 0) <= 0:
            raise UserError(_("Indique el saldo a la fecha de migración."))
        if self.currency_id.compare_amounts(self.migration_balance, self.amount_borrowed) > 0:
            raise UserError(_("El saldo de migración no puede ser mayor que la cantidad prestada."))
        historical = schedule[:first - 1]
        pending = schedule[first - 1:]
        if historical:
            # La última cuota histórica absorbe la diferencia con el saldo certificado.
            diff = (self.amount_borrowed - self.migration_balance) - sum(v['principal'] for v in historical)
            historical[-1]['principal'] = self._round(historical[-1]['principal'] + diff)
            self._create_schedule_lines(historical, is_historical=True)
        pending_lines = self._create_schedule_lines(pending)
        self.skip_until_date = pending_lines[:1].date
        self._recalculate_from(pending_lines[:1])

    def _recalculate_from(self, start_line, payment=None):
        """Recalcula las cuotas editables desde ``start_line`` (incluida).

        Las líneas fijas (causadas, históricas, abonos) se respetan. El
        balance final queda en cero con la misma tasa y número de cuotas.

        :param payment: cuota fija a mantener (abono con reducción de plazo);
            sobran cuotas, se eliminan.
        """
        self.ensure_one()
        if not start_line:
            return
        lines = self._sorted_lines()
        index = list(lines).index(start_line)
        rate = self.annual_rate
        balance = self._round(self.amount_borrowed - sum(lines[:index].mapped('principal')))
        prev_date = lines[index - 1].date if index else self._get_start_date()
        carried_interest = 0.0
        current_payment = None
        to_unlink = self.env['account.loan.line']
        tail = lines[index:]
        for pos, line in enumerate(tail):
            if not line._is_editable():
                if line.line_type == 'prepayment':
                    carried_interest += amortization.period_interest(balance, rate, prev_date, line.date)
                else:
                    carried_interest = 0.0
                balance = self._round(balance - line.principal)
                prev_date = line.date
                current_payment = None
                continue
            if self.currency_id.is_zero(balance) and payment:
                to_unlink |= line
                continue
            remaining = len(tail[pos:].filtered(lambda l: l._is_editable()))
            if current_payment is None:
                current_payment = payment or amortization.annuity(balance, rate, remaining)
            interest = self._round(carried_interest + amortization.period_interest(balance, rate, prev_date, line.date))
            carried_interest = 0.0
            if remaining == 1 and not payment:
                principal = balance
            else:
                principal = self._round(min(max(current_payment - interest, 0.0), balance))
            if payment and remaining == 1:
                principal = balance  # la última cuota que queda liquida el saldo
            line.write({'principal': principal, 'interest': interest})
            balance = self._round(balance - principal)
            prev_date = line.date
        if to_unlink:
            self._unlink_lines(to_unlink)
        self._sync_totals()

    # ------------------------------------------------------------------
    # Confirmación y reclasificaciones
    # ------------------------------------------------------------------
    def action_confirm(self):
        """Confirma el préstamo sin generar los asientos de las cuotas.

        Las cuotas se causan una a una con el botón «Causar»; el desembolso con
        «Causar desembolso». Solo se generan las reclasificaciones LP - CP.
        """
        for loan in self:
            if not loan.name:
                raise UserError(_("The loan name should be set."))
            if not loan.line_ids:
                raise UserError(_("Calcule o importe el plan de amortización antes de confirmar."))
            if loan.is_wrong_date:
                raise UserError(_("The loan date should be earlier than the loan lines date."))
            if float_compare(loan.amount_borrowed_difference, 0.0, precision_rounding=loan.currency_id.rounding) != 0:
                raise UserError(_(
                    "The loan amount %(loan_amount)s should be equal to the sum of the principals: %(principal_sum)s (difference %(principal_difference)s)",
                    loan_amount=loan.currency_id.format(loan.amount_borrowed),
                    principal_sum=loan.currency_id.format(sum(loan.line_ids.mapped('principal'))),
                    principal_difference=loan.currency_id.format(loan.amount_borrowed_difference),
                ))
            loan._sync_totals()
            loan._check_co_accounts()
            if not loan.payment_day:
                loan.payment_day = loan._get_payment_day()
            if not loan.disbursement_date:
                loan.disbursement_date = loan.date
            loan.state = 'running'
            loan._regenerate_reclassifications()
        return True

    def _regenerate_reclassifications(self):
        """(Re)crea las reclasificaciones LP - CP no publicadas según el plan vigente."""
        for loan in self.filtered(lambda l: l.state == 'running' and not l.no_reclassification):
            lines = loan._sorted_lines()
            installments = lines.filtered(lambda l: l.line_type == 'installment')
            today = fields.Date.context_today(loan)
            new_moves = self.env['account.move']
            for line in installments:
                reclass = line.generated_move_ids.filtered(lambda m: m.loan_move_kind == 'reclassification')
                if reclass.filtered(lambda m: m.state == 'posted'):
                    continue
                reclass.unlink()
                if line.is_historical or line == installments[-1]:
                    continue
                if loan.skip_until_date and line.date < loan.skip_until_date:
                    continue
                next_lines = installments.filtered(lambda l: l.date > line.date)[:12]
                amount = loan._round(sum(next_lines.mapped('principal')))
                if loan.currency_id.is_zero(amount):
                    continue
                from_date = format_date(self.env, next_lines[0].date, date_format='MM/y')
                to_date = format_date(self.env, next_lines[-1].date, date_format='MM/y')
                common = {
                    'company_id': loan.company_id.id,
                    'auto_post': 'at_date',
                    'generating_loan_line_id': line.id,
                    'is_loan_payment_move': False,
                    'loan_move_kind': 'reclassification',
                    'co_loan_id': loan.id,
                    'journal_id': loan.journal_id.id,
                    'partner_id': loan.partner_id.id,
                }
                period_end = line.date + relativedelta(day=31)

                def reclass_lines(debit_account, credit_account, ref):
                    return [
                        Command.create({'account_id': debit_account.id, 'partner_id': loan.partner_id.id,
                                        'debit': amount, 'name': ref}),
                        Command.create({'account_id': credit_account.id, 'partner_id': loan.partner_id.id,
                                        'credit': amount, 'name': ref}),
                    ]
                ref = f"{loan.name} - {_('Reclassification LT - ST')} {from_date} - {to_date}"
                rev_ref = f"{loan.name} - {_('Reversal reclassification LT - ST')} {from_date} - {to_date}"
                move, reverse = self.env['account.move'].create([
                    {**common, 'date': period_end, 'ref': ref,
                     'line_ids': reclass_lines(loan.long_term_account_id, loan.short_term_account_id, ref)},
                    {**common, 'date': period_end + relativedelta(days=1), 'ref': rev_ref,
                     'line_ids': reclass_lines(loan.short_term_account_id, loan.long_term_account_id, rev_ref)},
                ])
                reverse.reversed_entry_id = move
                new_moves |= move | reverse
            new_moves.filtered(lambda m: m.date <= today).action_post()

    # ------------------------------------------------------------------
    # Botones
    # ------------------------------------------------------------------
    def action_open_disbursement_wizard(self):
        self.ensure_one()
        if self.state != 'running':
            raise UserError(_("El desembolso solo se causa con el préstamo En proceso."))
        if self.is_migrated:
            raise UserError(_("Los créditos migrados no causan desembolso."))
        if self.is_disbursed:
            raise UserError(_("El desembolso ya fue causado."))
        return {
            'name': _('Causar desembolso'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.loan.disbursement.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_loan_id': self.id},
        }

    def action_open_adjust_wizard(self):
        self.ensure_one()
        if self.state != 'running':
            raise UserError(_("Solo se puede ajustar la amortización de un préstamo En proceso."))
        return {
            'name': _('Ajustar amortización'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.loan.adjust.wizard',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {'default_loan_id': self.id},
        }

    def action_open_disbursement_move(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move',
            'res_id': self.disbursement_move_id.id,
            'views': [(False, 'form')],
        }

    def action_open_loan_entries(self):
        action = super().action_open_loan_entries()
        action['domain'] = [('id', 'in', self._get_all_moves().ids)]
        return action

    def action_add_charge(self):
        """Abre el formulario para agregar un concepto desde el plan."""
        self.ensure_one()
        return {
            'name': _('Agregar concepto'),
            'type': 'ir.actions.act_window',
            'res_model': 'account.loan.charge',
            'view_mode': 'form',
            'views': [(self.env.ref('account_loans_co.account_loan_charge_view_form').id, 'form')],
            'target': 'new',
            'context': {'default_loan_id': self.id},
        }

    def action_cancel(self):
        self._unlink_or_reverse_co_moves()
        return super().action_cancel()

    def action_set_to_draft(self):
        self._unlink_or_reverse_co_moves()
        return super().action_set_to_draft()

    def _unlink_or_reverse_co_moves(self):
        moves = self.co_move_ids.filtered(lambda m: m.state != 'cancel' and not m.reversal_move_ids
                                          and not m.reversed_entry_id and not m.generating_loan_line_id)
        moves._unlink_or_reverse()

    # ------------------------------------------------------------------
    # Tabla editable (widget OWL)
    # ------------------------------------------------------------------
    def get_amortization_table(self):
        self.ensure_one()
        loan = self
        currency = loan.currency_id
        charges = loan.charge_ids.sorted(lambda c: (c.sequence, c.id))
        editable_state = loan.state in ('draft', 'running')
        rows = []
        balance = loan.amount_borrowed
        for line in loan._sorted_lines():
            balance -= line.principal
            values = {lc.loan_charge_id.id: lc.amount for lc in line.charge_ids}
            rows.append({
                'id': line.id,
                'sequence': line.sequence,
                'date': fields.Date.to_string(line.date),
                'line_type': line.line_type,
                'line_type_label': dict(line._fields['line_type'].selection).get(line.line_type),
                'principal': line.principal,
                'interest': line.interest,
                'charges': {str(c.id): values.get(c.id) for c in charges},
                'vat_amount': line.vat_amount,
                'total_amount': line.total_amount,
                'balance': currency.round(balance),
                'is_historical': line.is_historical,
                'is_posted': line.is_payment_move_posted,
                'editable': editable_state and line._is_editable(),
                'can_post': loan.state == 'running' and line._is_editable(),
                'move_id': line.payment_move_id.id or False,
                'move_name': line.payment_move_id.name or False,
            })
        lines = loan.line_ids
        return {
            'state': loan.state,
            'currency_id': currency.id,
            'columns': [{'id': str(c.id), 'name': c.name, 'amount_type': c.amount_type} for c in charges],
            'rows': rows,
            'totals': {
                'principal': sum(lines.mapped('principal')),
                'interest': sum(lines.mapped('interest')),
                'charges': {str(c.id): sum(c.line_charge_ids.mapped('amount')) for c in charges},
                'vat_amount': sum(lines.mapped('vat_amount')),
                'total_amount': sum(lines.mapped('total_amount')),
            },
            'can_add_charge': editable_state,
        }

    def update_amortization_cell(self, line_id, field_name, value):
        """Edita una celda del plan. Capital/intereses/fecha recalculan hacia abajo."""
        self.ensure_one()
        line = self.line_ids.filtered(lambda l: l.id == line_id)
        if not line:
            raise UserError(_("La cuota no pertenece a este préstamo."))
        if not line._is_editable():
            raise UserError(_("La cuota %s está causada o bloqueada y no se puede editar.", line.sequence))
        currency = self.currency_id
        if field_name.startswith('charge_'):
            charge = self.charge_ids.filtered(lambda c: str(c.id) == field_name[len('charge_'):])
            if not charge:
                raise UserError(_("El concepto no pertenece a este préstamo."))
            amount = currency.round(float(value or 0.0))
            if amount < 0:
                raise UserError(_("El valor no puede ser negativo."))
            line_charge = line.charge_ids.filtered(lambda lc: lc.loan_charge_id == charge)
            old = line_charge.amount if line_charge else 0.0
            if line_charge:
                line_charge.amount = amount
            elif amount:
                self.env['account.loan.line.charge'].create(
                    {'line_id': line.id, 'loan_charge_id': charge.id, 'amount': amount})
            self._log_cell_change(line, charge.name, currency.format(old), currency.format(amount))
            return True
        if field_name not in EDITABLE_TABLE_FIELDS:
            raise UserError(_("Campo no editable: %s", field_name))
        if field_name == 'date':
            new_date = fields.Date.to_date(value)
            if not new_date:
                raise UserError(_("Indique una fecha válida."))
            old_value = format_date(self.env, line.date)
            line.date = new_date
            self._log_cell_change(line, _('Fecha'), old_value, format_date(self.env, new_date))
            self._recalculate_from(line)
        else:
            amount = currency.round(float(value or 0.0))
            if amount < 0:
                raise UserError(_("El valor no puede ser negativo."))
            old_value = line[field_name]
            line[field_name] = amount
            label = line._fields[field_name].string if field_name != 'principal' else _('Capital')
            if field_name == 'interest':
                label = _('Intereses')
            self._log_cell_change(line, label, currency.format(old_value), currency.format(amount))
            if field_name == 'principal':
                if currency.compare_amounts(amount, self._get_balance_before(line)) > 0:
                    raise UserError(_("El capital de la cuota no puede superar el saldo pendiente."))
                next_line = self._next_editable_line(line)
                if next_line:
                    self._recalculate_from(next_line)
                else:
                    self._sync_totals()
            elif field_name == 'interest':
                self._sync_totals()
        self._regenerate_reclassifications()
        return True

    def _get_balance_before(self, line):
        lines = self._sorted_lines()
        index = list(lines).index(line)
        return self._round(self.amount_borrowed - sum(lines[:index].mapped('principal')))

    def _next_editable_line(self, line):
        lines = self._sorted_lines()
        index = list(lines).index(line)
        return lines[index + 1:].filtered(lambda l: l._is_editable())[:1]

    def _log_cell_change(self, line, label, old, new):
        if old == new:
            return
        self.message_post(body=_(
            "Plan editado - cuota %(seq)s (%(date)s): %(label)s %(old)s → %(new)s",
            seq=line.sequence, date=format_date(self.env, line.date), label=label, old=old, new=new))
