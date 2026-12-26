# -*- coding: utf-8 -*-

from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError


class PosSession(models.Model):
    _inherit = 'pos.session'

    # ------------------------------------------------------------------
    # 1. POS/CASH entries (bullets 1-2). Mandate orders are excluded from
    #    the native per-order accumulation entirely: natively, an invoiced
    #    order's payment is balanced within self.move_id by crediting the
    #    POS transitory receivable account (_get_invoice_receivable_vals),
    #    which mandate orders must never touch. Both legs of the exchange
    #    are therefore built explicitly here instead, with the first one in
    #    the Pin Purchase journal of the POS.
    # ------------------------------------------------------------------
    def _get_closed_orders(self):
        orders = super()._get_closed_orders()
        exclude_ids = self.env.context.get('pos_mandate_exclude_order_ids')
        if exclude_ids:
            orders = orders.filtered(lambda o: o.id not in exclude_ids)
        return orders

    def _accumulate_amounts(self, data):
        mandate_orders = self._get_closed_orders().filtered('has_mandate_product')
        data = super(PosSession, self.with_context(
            pos_mandate_exclude_order_ids=mandate_orders.ids,
        ))._accumulate_amounts(data)
        data['mandate_orders'] = mandate_orders
        return data

    def _create_account_move(self, balancing_account=False, amount_to_balance=0, bank_payment_method_diffs=None):
        data = super()._create_account_move(balancing_account, amount_to_balance, bank_payment_method_diffs)
        mandate_orders = data.get('mandate_orders') or self.env['pos.order']
        if mandate_orders:
            data['mandate_ar_lines'] = self._create_mandate_collection_entries(data, mandate_orders)
        return data

    def _create_mandate_collection_entries(self, data, mandate_orders):
        """Bullet 1: in the configured Pin Purchase journal, debit the invoice
        partner's own receivable and credit that journal's Transitory Account
        - a self-contained, self-balanced entry, so no POS transitory
        receivable is ever involved. Bullet 2: a matching counterpart that
        credits the same receivable (closing bullet 1's debit) - a real cash
        statement line for cash payments (matching the native "CASH"
        structure), a plain two-line move otherwise. Both legs are returned
        together for reconciliation under ref (2)."""
        pin_journal = self.config_id.pin_purchase_journal_id
        if not pin_journal.suspense_account_id:
            raise UserError(_(
                'Cannot close the session: set a Pin Purchase journal with a Transitory '
                'Account in the Point of Sale settings (%s).', self.config_id.display_name,
            ))
        lines_vals = []
        collections = []
        for order in mandate_orders:
            accounting_partner = self.env['res.partner']._find_accounting_partner(order.partner_id)
            ar_account = accounting_partner.property_account_receivable_id
            for payment in order.payment_ids:
                if self.currency_id.is_zero(payment.amount):
                    continue
                payment_method = payment.payment_method_id
                if payment_method.type == 'pay_later':
                    raise UserError(_(
                        'Pay Later payment methods are not supported for Mandate '
                        'Invoicing orders (order %s).', order.name,
                    ))
                amounts = self._update_amounts(
                    {'amount': 0.0, 'amount_converted': 0.0}, {'amount': payment.amount}, payment.payment_date,
                )
                lines_vals.append(self._debit_amounts({
                    'account_id': ar_account.id,
                    'partner_id': accounting_partner.id,
                    'name': _('Mandate Invoicing collection - %s', payment_method.name),
                }, amounts['amount'], amounts['amount_converted']))
                lines_vals.append(self._credit_amounts({
                    'account_id': pin_journal.suspense_account_id.id,
                    'name': _('Mandate Invoicing collection - %s', payment_method.name),
                }, amounts['amount'], amounts['amount_converted']))
                collections.append((payment, accounting_partner, ar_account, amounts))
        if not lines_vals:
            return self.env['account.move.line']

        move = self._post_mandate_move(pin_journal, lines_vals, self.name)
        ar_lines = move.line_ids.filtered('partner_id')
        for payment, accounting_partner, ar_account, amounts in collections:
            ar_lines |= self._create_mandate_collection_counterpart(payment, accounting_partner, ar_account, amounts)
        return ar_lines

    def _create_mandate_collection_counterpart(self, payment, accounting_partner, ar_account, amounts):
        payment_method = payment.payment_method_id
        if payment_method.type == 'cash':
            statement_line = self.env['account.bank.statement.line'].with_context(no_retrieve_partner=True).create(
                self._get_split_statement_line_vals(payment_method.journal_id, amounts['amount'], payment)
            )
            # Creating a bank statement line already posts its move; posting it
            # again would fail (some account.move._post() overrides, e.g.
            # l10n_co_bloodo, reject posting a move that isn't in draft state).
            if statement_line.move_id.state != 'posted':
                statement_line.move_id._post()
            return statement_line.move_id.line_ids.filtered(lambda line: line.account_id == ar_account)

        bank_account = payment_method.outstanding_account_id or payment_method.journal_id.default_account_id
        move = self._post_mandate_move(payment_method.journal_id, [
            self._debit_amounts({
                'account_id': bank_account.id,
                'name': _('Mandate Invoicing collection - %s', payment_method.name),
            }, amounts['amount'], amounts['amount_converted']),
            self._credit_amounts({
                'account_id': ar_account.id,
                'partner_id': accounting_partner.id,
                'name': _('Mandate Invoicing collection - %s', payment_method.name),
            }, amounts['amount'], amounts['amount_converted']),
        ], _('Mandate Invoicing collection - %s', payment.name or payment.pos_order_id.name))
        return move.line_ids.filtered(lambda line: line.account_id == ar_account)

    # ------------------------------------------------------------------
    # 2. Autonomous heritage for journal entries (entries 1-4 / refs 3-7), run right
    #    after the native reconciliation. The invoice is reconciled natively
    #    when the order is paid, leaving the POS transitory receivable open
    #    for each mandate payment (mandate orders are left out of the
    #    session's native accumulation); the first entry clears it.
    # ------------------------------------------------------------------
    def _reconcile_account_move_lines(self, data):
        data = super()._reconcile_account_move_lines(data)
        mandate_ar_lines = data.get('mandate_ar_lines')
        if mandate_ar_lines:
            self._reconcile_by_account_and_partner(mandate_ar_lines)
        mandate_orders = data.get('mandate_orders') or self.env['pos.order']
        if mandate_orders:
            self._create_autonomous_heritage_moves(mandate_orders)
        return data

    def _get_order_mandate_configs(self, order, configs_by_product):
        return [
            configs_by_product[product]
            for product in order.lines.mapped('product_id')
            if product in configs_by_product
        ]

    def _get_order_primary_journal(self, order, configs_by_product):
        """An order's invoice-receivable clearing (asiento 1) can only live on one
        journal/move. If its mandate products are configured on different journals,
        the first configured line (by sequence) decides which journal claims it; the
        other journals' moves are simply left to balance against their own default
        account for this order's bridge debit."""
        for line in order.lines.sorted('id'):
            config = configs_by_product.get(line.product_id)
            if config:
                return config.journal_id
        return self.env['account.journal']

    def _create_autonomous_heritage_moves(self, mandate_orders):
        configs = self.env['pos.mandate.billing.config'].search([('company_id', '=', self.company_id.id)])
        configs_by_product = {config.product_id: config for config in configs}

        orders_by_journal = defaultdict(lambda: self.env['pos.order'])
        for order in mandate_orders:
            for config in self._get_order_mandate_configs(order, configs_by_product):
                orders_by_journal[config.journal_id] |= order

        for journal, orders in orders_by_journal.items():
            self._create_autonomous_heritage_move_for_journal(journal, orders, configs_by_product)

    def _create_autonomous_heritage_move_for_journal(self, journal, orders, configs_by_product):
        first_move_lines, transitory_lines = self._prepare_heritage_first_entry(journal, orders, configs_by_product)
        if not first_move_lines:
            return
        first_move = self._post_mandate_move(journal, first_move_lines, _('Mandate Invoicing collection - %s', self.name))
        self._reconcile_by_account_and_partner(transitory_lines | first_move.line_ids)

        bridge_accounts = {
            config.bridge_account_id.id
            for config in configs_by_product.values()
            if config.journal_id == journal and config.bridge_account_id
        }
        bridge_lines = first_move.line_ids.filtered(lambda line: line.account_id.id in bridge_accounts)
        second_move_lines, bridge_debit_lines = self._prepare_heritage_second_entry(bridge_lines, configs_by_product)
        self._append_balancing_line(second_move_lines, journal)
        if second_move_lines:
            second_move = self._post_mandate_move(journal, second_move_lines, _('Mandate Invoicing bridge clearing - %s', self.name))
            self._reconcile_by_account_and_partner(bridge_debit_lines | second_move.line_ids)

        output_accounts = {
            config.output_account_id
            for order in orders
            for config in self._get_order_mandate_configs(order, configs_by_product)
            if config.journal_id == journal
        }
        for output_account in output_accounts:
            self._create_heritage_output_sweep(journal, output_account)

    def _prepare_heritage_first_entry(self, journal, orders, configs_by_product):
        """Entry 1: clear the open POS transitory receivable left by each order's
        payment (ref 3), and debit the collection bridge account per third
        party/product for the products that have one (ref 4). Whatever is not
        covered by a bridge account is balanced against the journal's default
        account."""
        lines_vals = []
        transitory_lines = self.env['account.move.line']
        invoices = self.env['account.move']
        transitory_account = self.company_id.account_default_pos_receivable_account_id
        bridge_amounts = defaultdict(float)

        for order in orders:
            if self._get_order_primary_journal(order, configs_by_product) == journal:
                transitory_lines |= order.payment_ids.account_move_id.line_ids.filtered(
                    lambda line: line.account_id == transitory_account and not line.reconciled
                )
                invoices |= order.account_move

            for line in order.lines:
                config = configs_by_product.get(line.product_id)
                if not config or config.journal_id != journal or not config.bridge_account_id:
                    continue
                if not line.mandate_partner_id:
                    raise UserError(_(
                        'The Sales Order line for product "%(product)s" on order %(order)s has '
                        'no Contact/Third Party: the Mandate Invoicing accounting entries cannot '
                        'be generated.', product=line.product_id.display_name, order=order.name,
                    ))
                key = (line.mandate_partner_id, config.bridge_account_id)
                # price_subtotal_incl is always positive, even on a refund line -
                # the sign of the line is only carried by qty. Without correcting
                # for it, a refund would debit the bridge account a second time
                # instead of reversing the original sale's debit.
                signed_amount = line.price_subtotal_incl if line.qty >= 0 else -line.price_subtotal_incl
                bridge_amounts[key] += signed_amount

        credit_amount = sum(transitory_lines.mapped('balance'))
        if not self.currency_id.is_zero(credit_amount):
            lines_vals.append({
                'account_id': transitory_account.id,
                'name': _('Mandate Invoicing collection - %s', ', '.join(invoices.mapped('name'))),
                'debit': credit_amount < 0 and -credit_amount or 0.0,
                'credit': credit_amount > 0 and credit_amount or 0.0,
            })

        for (partner, bridge_account), amount in bridge_amounts.items():
            if self.currency_id.is_zero(amount):
                continue
            lines_vals.append({
                'account_id': bridge_account.id,
                'partner_id': partner.id,
                'name': _('Mandate Invoicing collection bridge - %s', partner.display_name),
                'debit': amount > 0 and amount or 0.0,
                'credit': amount < 0 and -amount or 0.0,
            })

        self._append_balancing_line(lines_vals, journal)
        return lines_vals, transitory_lines

    def _prepare_heritage_second_entry(self, bridge_lines, configs_by_product):
        """Entry 2: credit the collection bridge account per third party, clearing
        that third party's pending balance there, and debit the output account
        configured for the corresponding product (ref 5)."""
        lines_vals = []
        output_account_by_bridge = {}
        for config in configs_by_product.values():
            if config.bridge_account_id:
                output_account_by_bridge[config.bridge_account_id] = config.output_account_id

        for bridge_account in bridge_lines.mapped('account_id'):
            output_account = output_account_by_bridge.get(bridge_account)
            if not output_account:
                continue
            open_lines = self.env['account.move.line'].search([
                ('account_id', '=', bridge_account.id),
                ('reconciled', '=', False),
                ('parent_state', '=', 'posted'),
                ('company_id', '=', self.company_id.id),
            ])
            for partner, partner_lines in open_lines.grouped('partner_id').items():
                residual = sum(partner_lines.mapped('balance'))
                if self.currency_id.is_zero(residual):
                    continue
                lines_vals.append({
                    'account_id': bridge_account.id,
                    'partner_id': partner.id,
                    'name': _('Mandate Invoicing bridge clearing - %s', partner.display_name),
                    'debit': residual < 0 and -residual or 0.0,
                    'credit': residual > 0 and residual or 0.0,
                })
                lines_vals.append({
                    'account_id': output_account.id,
                    'partner_id': partner.id,
                    'name': _('Mandate Invoicing output - %s', partner.display_name),
                    'debit': residual > 0 and residual or 0.0,
                    'credit': residual < 0 and -residual or 0.0,
                })
        return lines_vals, bridge_lines

    def _create_heritage_output_sweep(self, journal, output_account):
        """Asientos 3 y 4: clear every open item of every third party sitting in an
        output account (accumulated over time, across sessions/orders), reconciling
        each third party separately so balances never cross between partners."""
        open_lines = self.env['account.move.line'].search([
            ('account_id', '=', output_account.id),
            ('reconciled', '=', False),
            ('parent_state', '=', 'posted'),
            ('company_id', '=', self.company_id.id),
        ])
        if not open_lines:
            return
        lines_vals = []
        for partner, partner_lines in open_lines.grouped('partner_id').items():
            residual = sum(partner_lines.mapped('balance'))
            if self.currency_id.is_zero(residual):
                continue
            lines_vals.append({
                'account_id': output_account.id,
                'partner_id': partner.id,
                'name': _('Mandate Invoicing output sweep - %s', partner.display_name),
                'debit': residual < 0 and -residual or 0.0,
                'credit': residual > 0 and residual or 0.0,
            })
        if not lines_vals:
            self._reconcile_by_account_and_partner(open_lines)
            return
        self._append_balancing_line(lines_vals, journal)
        move = self._post_mandate_move(journal, lines_vals, _('Mandate Invoicing output sweep - %s', self.name))
        self._reconcile_by_account_and_partner(open_lines | move.line_ids)

    def _append_balancing_line(self, lines_vals, journal):
        total = sum(line['debit'] - line['credit'] for line in lines_vals)
        if self.currency_id.is_zero(total):
            return
        lines_vals.append({
            'account_id': journal.default_account_id.id,
            'name': _('Mandate Invoicing balancing line'),
            'debit': total < 0 and -total or 0.0,
            'credit': total > 0 and total or 0.0,
        })

    def _post_mandate_move(self, journal, lines_vals, ref):
        move = self.env['account.move'].create({
            'journal_id': journal.id,
            'date': fields.Date.context_today(self),
            'ref': ref,
            'line_ids': [(0, 0, vals) for vals in lines_vals],
        })
        if move.state != 'posted':
            move._post()
        return move

    def _reconcile_by_account_and_partner(self, lines):
        for account in lines.mapped('account_id').filtered('reconcile'):
            account_lines = lines.filtered(lambda line: line.account_id == account and not line.reconciled)
            for partner_lines in account_lines.grouped('partner_id').values():
                partner_lines.with_context(no_cash_basis=True).reconcile()
