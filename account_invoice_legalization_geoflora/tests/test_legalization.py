from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestInvoiceLegalization(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.sudo().group_ids = [Command.link(cls.env.ref('sales_team.group_sale_salesman').id)]
        cls.invoice_journal = cls.company_data['default_journal_sale']
        cls.invoice_journal.write({'is_einvoicing': False, 'legalization_role': 'invoice'})
        cls.invoice_journal.create_journal_sequence()
        cls.reversal_journal = cls.invoice_journal.copy({
            'name': 'Legalization reversals', 'code': 'LREV', 'legalization_role': 'reversal'})
        cls.fe_journal = cls.invoice_journal.copy({
            'name': 'Legalization FE', 'code': 'LFE', 'is_einvoicing': True, 'legalization_role': 'fe'})
        cls.incoterm = cls.env['account.incoterms'].search([], limit=1)
        cls.cutoff = date(2026, 10, 31)
        cls.maturity = date(2026, 11, 30)
        cls.currency = cls.env.ref('base.USD')
        cls.cop = cls.env.ref('base.COP')
        cls.cop.active = True
        # No transport calls are used in these accounting tests.
        cls.env.company.type_einvoicing = False
        cls.company_data['default_journal_bank'].create_journal_sequence()

    def _invoice(self, amount=100, currency=None, rate=None, partner=None, taxes=None):
        invoice = self.env['account.move'].create({
            'move_type': 'out_invoice', 'partner_id': (partner or self.partner_a).id,
            'journal_id': self.invoice_journal.id, 'invoice_date': '2026-10-01',
            'invoice_date_due': self.maturity, 'invoice_payment_term_id': False,
            'currency_id': (currency or self.currency).id,
            'invoice_incoterm_id': self.incoterm.id, 'webflor_invoice_number': 'WF-100',
            'invoice_origin': 'SO-100',
            'invoice_line_ids': [Command.create({
                'product_id': self.product_a.id, 'name': 'Flowers', 'quantity': 1,
                'price_unit': amount, 'account_id': self.company_data['default_account_revenue'].id,
                'tax_ids': [Command.set(taxes.ids if taxes else [])],
            })],
        })
        if rate:
            invoice.invoice_currency_rate = rate
        invoice.action_post()
        return invoice

    def _reverse(self, invoices):
        return invoices._legalization_reverse(self.cutoff, self.reversal_journal)

    def _fe(self, invoices, **kwargs):
        return invoices._legalization_create_fe(self.cutoff, self.fe_journal, 'source', **kwargs)

    def test_same_maturity_keeps_distinct_origins_and_net_balance(self):
        invoices = self._invoice(100) | self._invoice(200) | self._invoice(300)
        reversals = self._reverse(invoices)
        self.assertEqual(set(reversals.mapped('state')), {'posted'})
        self.assertTrue(all(invoices._legalization_receivable_lines().mapped('reconciled')))
        self.assertEqual(sum(invoices.mapped('amount_residual')), 0)
        self.assertEqual(set(invoices.mapped('legalization_state')), {'to_legalize'})
        fe = self._fe(invoices)
        self.assertEqual(len(fe), 1)
        self.assertEqual(fe.state, 'draft')
        self.assertEqual(len(fe.invoice_line_ids), 3)
        terms = fe.line_ids.filtered(lambda l: l.display_type == 'payment_term')
        self.assertEqual(len(terms), 3)
        self.assertEqual(set(terms.invoice_origen_id.ids), set(invoices.ids))
        self.assertEqual(set(terms.mapped('date_maturity')), {self.maturity})
        self.assertEqual(fe.invoice_date_due, self.maturity)
        self.assertEqual(sorted(terms.mapped('amount_currency')), [100, 200, 300])
        for line in terms:
            self.assertIn(line.invoice_origen_id.name, line.name)
            self.assertIn('WF-100', line.name)
            self.assertIn('SO-100', line.name)
        fe.write({'invoice_date': '2026-10-30'})
        fe.action_post()
        self.assertEqual(len(fe.line_ids.filtered(lambda l: l.display_type == 'payment_term')), 3)
        revenue_lines = (invoices | reversals | fe).line_ids.filtered(
            lambda l: l.account_id == self.company_data['default_account_revenue'])
        self.assertAlmostEqual(sum(revenue_lines.mapped('amount_currency')), -600)

    def test_reversal_retains_original_rate(self):
        invoice = self._invoice(123.45, currency=self.cop, rate=3100)
        old_balances = {line.account_id.id: line.balance for line in invoice.line_ids}
        reversal = self._reverse(invoice)
        self.assertEqual(reversal.invoice_currency_rate, invoice.invoice_currency_rate)
        for line in reversal.line_ids:
            self.assertAlmostEqual(line.balance, -old_balances[line.account_id.id], places=2)
        self.assertTrue(all(invoice._legalization_receivable_lines().mapped('reconciled')))
        self.assertTrue(all(invoice._legalization_receivable_lines().mapped(
            lambda line: line.amount_residual_currency == 0)))

    def test_company_currency_and_taxes(self):
        invoice = self._invoice(110, currency=self.env.company.currency_id, taxes=self.tax_sale_a)
        self._reverse(invoice)
        fe = self._fe(invoice)
        self.assertAlmostEqual(fe.amount_total, invoice.amount_total)
        self.assertEqual(fe.invoice_line_ids.tax_ids, invoice.invoice_line_ids.tax_ids)
        fe.action_post()
        self.assertAlmostEqual(fe.amount_residual, invoice.amount_total)

    def test_reject_partial_payment_before_any_reversal(self):
        invoice = self._invoice()
        second = self._invoice(200)
        payment = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.company_data['default_journal_bank'].id,
            'date': '2026-10-02', 'line_ids': [
                Command.create({'account_id': invoice._legalization_receivable_lines().account_id.id,
                                'partner_id': self.partner_a.id, 'credit': 30}),
                Command.create({'account_id': self.company_data['default_account_revenue'].id,
                                'debit': 30}),
            ],
        })
        payment.action_post()
        (invoice._legalization_receivable_lines() | payment.line_ids.filtered(
            lambda l: l.account_id.account_type == 'asset_receivable')).reconcile()
        with self.assertRaises(UserError):
            self._reverse(invoice | second)
        self.assertFalse(second.reversion_id)
        self.assertTrue(invoice._legalization_receivable_lines().matched_credit_ids)

    def test_protect_original_and_reversal(self):
        invoice = self._invoice()
        reversal = self._reverse(invoice)
        for move in invoice | reversal:
            with self.assertRaises(UserError):
                move.button_draft()
            with self.assertRaises(UserError):
                move.button_cancel()
            with self.assertRaises(UserError):
                move._reverse_moves()
            with self.assertRaises(UserError):
                move._legalization_receivable_lines().remove_move_reconcile()
        with self.assertRaises(UserError):
            self._reverse(invoice)

    def test_group_by_partner_and_no_duplicate_fe(self):
        invoices = self._invoice() | self._invoice(partner=self.partner_b)
        self._reverse(invoices)
        fes = self._fe(invoices)
        self.assertEqual(len(fes), 2)
        with self.assertRaises(UserError):
            self._fe(invoices)

    def test_order_quantities_are_preserved_net(self):
        order = self.env['sale.order'].create({
            'partner_id': self.partner_a.id,
            'order_line': [Command.create({'product_id': self.product_a.id,
                                          'product_uom_qty': 1, 'price_unit': 100})],
        })
        invoice = self._invoice()
        invoice.invoice_line_ids.sale_line_ids = [Command.set(order.order_line.ids)]
        self.assertEqual(order.order_line.qty_invoiced, 1)
        self._reverse(invoice)
        self.assertEqual(order.order_line.qty_invoiced, 0)
        fe = self._fe(invoice)
        self.assertEqual(fe.invoice_line_ids.sale_line_ids, order.order_line)
        self.assertEqual(order.order_line.qty_invoiced, 1)

    def test_locked_date_and_wrong_journal(self):
        invoice = self._invoice()
        self.env.company.fiscalyear_lock_date = self.cutoff
        with self.assertRaises(UserError):
            self._reverse(invoice)
        self.env.company.fiscalyear_lock_date = False
        with self.assertRaises(UserError):
            invoice._legalization_reverse(self.cutoff, self.fe_journal)
        self.assertFalse(invoice.reversion_id)

    def test_single_fe_term_and_rounding(self):
        invoices = self._invoice(33.33) | self._invoice(33.33) | self._invoice(33.34)
        self._reverse(invoices)
        term = self.env['account.payment.term'].create({
            'name': '30 days legalization',
            'line_ids': [Command.create({'value': 'percent', 'value_amount': 100, 'nb_days': 30})],
        })
        fe = invoices._legalization_create_fe(self.cutoff, self.fe_journal, 'fe', term)
        terms = fe.line_ids.filtered(lambda l: l.display_type == 'payment_term')
        self.assertEqual(len(terms), 3)
        self.assertEqual(set(terms.mapped('date_maturity')), {date(2026, 11, 30)})
        self.assertEqual(fe.invoice_date_due, date(2026, 11, 30))
        self.assertAlmostEqual(sum(terms.mapped('amount_currency')), fe.amount_total)
        self.assertAlmostEqual(sum(fe.line_ids.mapped('balance')), 0)

    def test_draft_does_not_send(self):
        invoice = self._invoice()
        self._reverse(invoice)
        wizard = self.env['geoflora.invoice.legalize'].create({
            'move_ids': [Command.set(invoice.ids)], 'company_id': invoice.company_id.id,
            'date': self.cutoff, 'journal_id': self.fe_journal.id,
        })
        with patch.object(type(invoice), 'rechnung_senden') as send:
            wizard.action_create_fe()
            send.assert_not_called()
        self.assertEqual(invoice.fe_legalizacion_id.state, 'draft')

    def test_material_difference_cannot_be_posted(self):
        invoice = self._invoice()
        self._reverse(invoice)
        fe = self._fe(invoice)
        fe.invoice_line_ids.price_unit = 120
        with self.assertRaises(ValidationError):
            fe.action_post()

    def test_usd_in_cop_company_uses_fe_rate(self):
        self.env.company.currency_id = self.cop
        self.env['res.currency.rate'].create([
            {'currency_id': self.cop.id, 'company_id': self.env.company.id,
             'name': self.cutoff, 'rate': 1},
            {'currency_id': self.currency.id, 'company_id': self.env.company.id,
             'name': self.cutoff, 'rate': 1 / 3200},
        ])
        invoices = (self._invoice(100, rate=1 / 3100)
                    | self._invoice(200, rate=1 / 3150)
                    | self._invoice(300, rate=1 / 3300))
        self._reverse(invoices)
        fe = self._fe(invoices)
        fe.action_post()
        self.assertEqual(fe.amount_total, 600)
        self.assertAlmostEqual(fe.amount_total_signed, 1920000, places=2)
        self.assertEqual(fe._get_payment_exchange_rate()['SourceCurrencyBaseRate'], 3200)
        self.assertEqual(sorted(fe._legalization_receivable_lines().mapped('balance')),
                         [320000, 640000, 960000])
        self.assertTrue(all(invoices._legalization_receivable_lines().mapped('reconciled')))
        cop_invoice = self._invoice(150000, currency=self.cop)
        self._reverse(cop_invoice)
        cop_fe = self._fe(cop_invoice)
        cop_fe.action_post()
        self.assertEqual(cop_fe.amount_total_signed, 150000)

    def test_post_and_send_uses_connector_once(self):
        invoice = self._invoice()
        self._reverse(invoice)
        self.env.company.type_einvoicing = 'edi_dir'
        wizard = self.env['geoflora.invoice.legalize'].create({
            'move_ids': [Command.set(invoice.ids)], 'company_id': invoice.company_id.id,
            'date': self.cutoff, 'journal_id': self.fe_journal.id, 'post_and_send': True,
        })
        with patch.object(type(invoice), 'xml_datei_erhalten'), \
                patch.object(type(invoice), 'rechnung_senden') as send:
            wizard.action_create_fe()
            send.assert_called_once()
        self.assertEqual(invoice.fe_legalizacion_id.state, 'posted')

    def test_discount_analytic_and_product_detail_are_copied(self):
        invoice = self._invoice()
        invoice.button_draft()
        plan = self.env['account.analytic.plan'].create({'name': 'Legalization analytic plan'})
        analytic = self.env['account.analytic.account'].create({
            'name': 'Legalization analytic account', 'plan_id': plan.id})
        invoice.invoice_line_ids.write({'quantity': 3, 'discount': 10,
                                       'analytic_distribution': {str(analytic.id): 100}})
        invoice.action_post()
        self._reverse(invoice)
        fe = self._fe(invoice)
        self.assertEqual(fe.invoice_line_ids.quantity, 3)
        self.assertEqual(fe.invoice_line_ids.discount, 10)
        self.assertEqual(fe.invoice_line_ids.price_unit, 100)
        self.assertEqual(fe.invoice_line_ids.analytic_distribution, invoice.invoice_line_ids.analytic_distribution)
        self.assertEqual(fe.invoice_line_ids.legalization_source_line_id, invoice.invoice_line_ids)

    def test_same_journal_internal_flow_does_not_generate_or_send_xml(self):
        # Even with DIAN enabled company-wide, this journal never invokes it.
        self.env.company.type_einvoicing = 'edi_dir'
        with patch.object(self.env.registry['account.move'], 'xml_datei_erhalten') as xml, \
                patch.object(self.env.registry['account.move'], 'rechnung_senden') as send:
            invoices = self._invoice(100) | self._invoice(200)
            invoices.invoice_incoterm_id = False  # Internal accumulation is not an export FE.
            action = invoices.action_open_legalization_reverse()
            reverse_wizard = self.env['geoflora.invoice.reverse'].with_context(
                **action['context']).create({'date': self.cutoff})
            self.assertEqual(reverse_wizard.journal_id, self.invoice_journal)
            reverse_wizard.action_reverse()
            self.assertEqual(invoices.reversion_id.journal_id, self.invoice_journal)
            self.assertTrue(all(invoices._legalization_receivable_lines().mapped('reconciled')))
            action = invoices.action_open_legalization_internal()
            wizard = self.env['geoflora.invoice.legalize'].with_context(
                **action['context']).create({'date': self.cutoff, 'post_internal': True})
            wizard.action_create_fe()
            result = invoices.fe_legalizacion_id
            self.assertEqual(result.journal_id, self.invoice_journal)
            self.assertEqual(result.legalization_document_type, 'internal')
            self.assertEqual(result.state, 'posted')
            self.assertEqual(result.legalization_state, 'fe')
            self.assertFalse(result.fe_xml_file)
            self.assertFalse(result.fe_send_later)
            self.assertEqual(result.amount_total, 300)
            self.assertEqual(result.invoice_date_due, self.maturity)
            self.assertEqual(sorted(result._legalization_receivable_lines().mapped('amount_currency')), [100, 200])
            self.assertEqual(result._legalization_receivable_lines().invoice_origen_id, invoices)
            self.assertAlmostEqual(sum((invoices | invoices.reversion_id | result).line_ids.filtered(
                lambda l: l.account_id == self.company_data['default_account_revenue']).mapped('balance')), -300)
            xml.assert_not_called()
            send.assert_not_called()
        with self.assertRaises(UserError):
            result.action_open_legalization_reverse()
        with self.assertRaises(UserError):
            wizard.action_create_fe()

    def test_internal_draft_and_dian_option_validation(self):
        invoice = self._invoice()
        self._reverse(invoice)
        wizard = self.env['geoflora.invoice.legalize'].create({
            'move_ids': [Command.set(invoice.ids)], 'company_id': invoice.company_id.id,
            'date': self.cutoff, 'journal_id': self.invoice_journal.id, 'document_type': 'internal', 'post_and_send': True,
        })
        with self.assertRaises(UserError):
            wizard.action_create_fe()
        self.assertFalse(invoice.fe_legalizacion_id)
        wizard.post_and_send = False
        wizard.action_create_fe()
        result = invoice.fe_legalizacion_id
        self.assertEqual(result.state, 'draft')
        self.assertEqual(result.legalization_document_type, 'internal')
        result.journal_id = self.fe_journal
        with self.assertRaises(ValidationError):
            result.action_post()

    def test_electronic_journal_rejects_internal_publish(self):
        invoice = self._invoice()
        self._reverse(invoice)
        wizard = self.env['geoflora.invoice.legalize'].create({
            'move_ids': [Command.set(invoice.ids)], 'company_id': invoice.company_id.id,
            'date': self.cutoff, 'journal_id': self.fe_journal.id, 'post_internal': True,
        })
        with self.assertRaises(UserError):
            wizard.action_create_fe()
        self.assertFalse(invoice.fe_legalizacion_id)

    def test_internal_foreign_currency_uses_accounting_rate(self):
        self.env.company.currency_id = self.cop
        self.env['res.currency.rate'].create([
            {'currency_id': self.cop.id, 'company_id': self.env.company.id,
             'name': self.cutoff, 'rate': 1},
            {'currency_id': self.currency.id, 'company_id': self.env.company.id,
             'name': self.cutoff, 'rate': 1 / 3209.78},
        ])
        sources = self._invoice(100, rate=1 / 3100) | self._invoice(200, rate=1 / 3300)
        sources._legalization_reverse(self.cutoff, self.invoice_journal)
        result = sources._legalization_create_fe(self.cutoff, self.invoice_journal, 'source')
        result.action_post()
        self.assertAlmostEqual(result.amount_total_signed, 962934, places=2)
        self.assertEqual(sorted(result._legalization_receivable_lines().mapped('balance')), [320978, 641956])
        self.assertTrue(all(sources._legalization_receivable_lines().mapped('reconciled')))

    def test_electronic_accumulation_rounding_taxed_usd(self):
        self.env.company.currency_id = self.cop
        self.env['res.currency.rate'].create([
            {'currency_id': self.cop.id, 'company_id': self.env.company.id,
             'name': self.cutoff, 'rate': 1},
            {'currency_id': self.currency.id, 'company_id': self.env.company.id,
             'name': self.cutoff, 'rate': 1 / 3209.78},
        ])
        tax = self.tax_sale_a.copy({'name': 'IVA 19 rounding regression', 'amount': 19})
        sources = self.env['account.move']
        for amount in [2911.18, 42, 86, 4356, 163.20]:
            sources |= self._invoice(amount, currency=self.currency, rate=1, taxes=tax)
        self._reverse(sources)
        fe = self._fe(sources)
        expected = self.cop.round(fe.amount_total * 3209.78)
        self.assertAlmostEqual(sum(fe._legalization_receivable_lines().mapped('balance')), expected, places=2)
        self.assertAlmostEqual(sum(fe.line_ids.mapped('balance')), 0, places=2)
        self.assertEqual(len(fe._legalization_receivable_lines()), 5)
        self.assertAlmostEqual(sum(fe._legalization_receivable_lines().mapped('amount_currency')), fe.amount_total, places=2)
        original_amounts = {line.id: line.amount_currency for line in fe.line_ids}
        before = {line.id: line.balance for line in fe.line_ids}
        fe._legalization_align_fe_conversion()
        self.assertEqual(before, {line.id: line.balance for line in fe.line_ids})
        self.assertAlmostEqual(sum(fe.line_ids.filtered('tax_line_id').mapped('balance')),
                               self.cop.round(sum(fe.line_ids.filtered('tax_line_id').mapped('amount_currency')) * 3209.78), places=2)
        # Date/rate edits recalculate native taxes; posting must realign again.
        fe.invoice_currency_rate = 1 / 3210.137
        self.assertEqual(original_amounts, {line.id: line.amount_currency for line in fe.line_ids})
        expected = self.cop.round(fe.amount_total * 3210.14)
        fe.action_post()
        self.assertAlmostEqual(sum(fe._legalization_receivable_lines().mapped('balance')), expected, places=2)
        self.assertAlmostEqual(sum(fe.line_ids.mapped('balance')), 0, places=2)
        self.assertEqual(original_amounts, {line.id: line.amount_currency for line in fe.line_ids})
        self.assertEqual(fe._get_payment_exchange_rate()['SourceCurrencyBaseRate'], 3210.14)

    def test_electronic_conversion_rejects_material_accounting_difference(self):
        self.env.company.currency_id = self.cop
        self.env['res.currency.rate'].create([
            {'currency_id': self.cop.id, 'company_id': self.env.company.id,
             'name': self.cutoff, 'rate': 1},
            {'currency_id': self.currency.id, 'company_id': self.env.company.id,
             'name': self.cutoff, 'rate': 1 / 3200},
        ])
        invoice = self._invoice(100, rate=1 / 3100)
        self._reverse(invoice)
        fe = self._fe(invoice)
        product = fe.invoice_line_ids[0]
        term = fe._legalization_receivable_lines()[0]
        fe.write({'line_ids': [Command.update(product.id, {'balance': product.balance - 1000}),
                               Command.update(term.id, {'balance': term.balance + 1000})]})
        with self.assertRaises(ValidationError):
            fe.action_post()
        self.assertEqual(fe.state, 'draft')

    def test_electronic_action_only_active_fe_journals(self):
        invoice = self._invoice()
        self._reverse(invoice)
        action = invoice.action_open_legalization_fe()
        self.assertNotIn('default_journal_id', action['context'])
        wizard = self.env['geoflora.invoice.legalize'].with_context(**action['context']).create({
            'date': self.cutoff})
        self.assertEqual(wizard.document_type, 'electronic')
        self.assertEqual(wizard.journal_id, self.fe_journal)
        wizard.journal_id = self.invoice_journal
        with self.assertRaises(UserError):
            wizard.action_create_fe()
        self.fe_journal.active = False
        wizard.journal_id = self.fe_journal
        with self.assertRaises(UserError):
            wizard.action_create_fe()
        self.assertFalse(invoice.fe_legalizacion_id)
        values = self.env['geoflora.invoice.legalize'].with_context(**action['context']).default_get(
            ['company_id', 'document_type', 'journal_id'])
        self.assertFalse(values['journal_id'])

    def test_receivable_at_cutoff_before_and_after_legalization(self):
        # Aged receivable deducts reconciliations only up to the report cutoff,
        # using account.partial.reconcile.max_date, not today's residual alone.
        sources = self._invoice(100) | self._invoice(200)

        def open_lines(moves, cutoff):
            self.env.flush_all()
            self.env.cr.execute('''
                SELECT l.id, l.balance
                    - COALESCE((SELECT SUM(p.amount) FROM account_partial_reconcile p
                                WHERE p.debit_move_id=l.id AND p.max_date <= %s), 0)
                    + COALESCE((SELECT SUM(p.amount) FROM account_partial_reconcile p
                                WHERE p.credit_move_id=l.id AND p.max_date <= %s), 0)
                FROM account_move_line l JOIN account_account a ON a.id=l.account_id
                WHERE l.move_id IN %s AND l.date <= %s AND a.account_type='asset_receivable'
            ''', [cutoff, cutoff, tuple(moves.ids), cutoff])
            return {line_id: balance for line_id, balance in self.env.cr.fetchall()
                    if not self.env.company.currency_id.is_zero(balance)}

        self.assertEqual(sum(open_lines(sources, self.cutoff).values()), 300)
        reversals = self._reverse(sources)
        self.assertFalse(open_lines(sources | reversals, self.cutoff))
        self.assertEqual(sum(open_lines(sources | reversals, date(2026, 10, 30)).values()), 300)
        accumulated = self._fe(sources)
        accumulated.action_post()
        balances = open_lines(sources | reversals | accumulated, self.cutoff)
        self.assertEqual(set(balances), set(accumulated._legalization_receivable_lines().ids))
        self.assertEqual(sum(balances.values()), 300)

    def test_customer_statement_filters_reconciled_legalization_at_cutoff(self):
        from odoo.tools import SQL

        statement = self.env.ref('account_reports.customer_statement_report', raise_if_not_found=False)
        if not statement:
            self.skipTest('Customer Statement requires the optional account_reports engine')

        def report_lines(report, date_from, date_to):
            self.env.flush_all()
            options = report.get_options({
                'date': {'date_from': date_from, 'date_to': date_to, 'mode': 'range', 'filter': 'custom'},
                'partner_ids': [self.partner_a.id], 'selected_variant_id': report.id,
            })
            self.assertEqual(options['report_id'], report.id)
            group = next(iter(report._split_options_per_column_group(options).values()))
            query = report._get_report_query(group, 'from_beginning')
            if report == statement:
                self.assertEqual(group['geoflora_legalization_cutoff'], date_to)
            return {row[0] for row in self.env.execute_query(SQL(
                'SELECT account_move_line.id FROM %s WHERE %s', query.from_clause, query.where_clause))}

        source = self._invoice()
        source_lines = set(source._legalization_receivable_lines().ids)
        self.assertTrue(source_lines <= report_lines(statement, '2026-01-01', '2026-10-31'))
        reversal = self._reverse(source)
        hidden = source_lines | set(reversal._legalization_receivable_lines().ids)
        self.assertTrue(all((source | reversal)._legalization_receivable_lines().mapped('reconciled')))
        self.assertFalse(hidden & report_lines(statement, '2026-01-01', '2026-10-31'),
                         str((source | reversal)._legalization_receivable_lines().read(['date', 'reconciled', 'balance'])))
        self.assertTrue(source_lines <= report_lines(statement, '2026-01-01', '2026-10-30'))
        accumulated = self._fe(source)
        accumulated.action_post()
        self.assertTrue(set(accumulated._legalization_receivable_lines().ids)
                        <= report_lines(statement, '2026-01-01', '2026-10-31'))
        ledger = self.env.ref('account_reports.partner_ledger_report')
        self.assertTrue(hidden <= report_lines(ledger, '2026-01-01', '2026-10-31'))

    def test_reversal_restores_historical_tax_rounding(self):
        self.env.company.currency_id = self.cop
        self.env['res.currency.rate'].create([
            {'currency_id': self.cop.id, 'company_id': self.env.company.id,
             'name': '2026-01-01', 'rate': 1},
            {'currency_id': self.currency.id, 'company_id': self.env.company.id,
             'name': '2026-01-01', 'rate': 1 / 3209.78},
        ])
        tax = self.tax_sale_a.copy({'name': 'IVA historical reversal', 'amount': 19})
        for amount in (1021.46, 2911.18, 33.33):
            source = self._invoice(amount, rate=1 / 3100, taxes=tax)
            original = {line.id: (line.balance, line.amount_currency) for line in source.line_ids}
            reverse = self._reverse(source)
            self.assertEqual(reverse.state, 'posted')
            self.assertEqual(reverse.invoice_currency_rate, source.invoice_currency_rate)
            self.assertEqual(source.amount_residual, 0)
            self.assertEqual(reverse.amount_residual, 0)
            self.assertTrue(all((source | reverse)._legalization_receivable_lines().mapped('reconciled')))
            self.assertEqual(original, {line.id: (line.balance, line.amount_currency) for line in source.line_ids})
            for lines in (source | reverse).line_ids.grouped(
                    lambda line: (line.account_id.id, line.currency_id.id, line.display_type)).values():
                self.assertTrue(self.cop.is_zero(sum(lines.mapped('balance'))))
                self.assertTrue(self.currency.is_zero(sum(lines.mapped('amount_currency'))))

    def test_reversal_still_rejects_different_refund_tax_account(self):
        tax = self.tax_sale_a.copy({'name': 'Different refund account', 'amount': 19})
        tax.refund_repartition_line_ids.filtered(
            lambda line: line.repartition_type == 'tax').account_id = self.company_data['default_account_expense']
        invoice = self._invoice(1021.46, taxes=tax)
        with self.assertRaises(UserError), self.env.cr.savepoint():
            self._reverse(invoice)
        self.assertFalse(invoice.reversion_id)
        self.assertGreater(invoice.amount_residual, 0)

    def test_reversal_still_rejects_material_amount_difference(self):
        invoice = self._invoice(100, taxes=self.tax_sale_a)
        original_reverse = type(invoice)._reverse_moves

        def changed_reverse(records, *args, **kwargs):
            reverse = original_reverse(records, *args, **kwargs)
            tax_line = reverse.line_ids.filtered('tax_line_id')[:1]
            term_line = reverse._legalization_receivable_lines()[:1]
            reverse.with_context(skip_invoice_sync=True).write({'line_ids': [
                Command.update(tax_line.id, {'balance': tax_line.balance + 1000,
                                             'amount_currency': tax_line.amount_currency + 1000}),
                Command.update(term_line.id, {'balance': term_line.balance - 1000,
                                              'amount_currency': term_line.amount_currency - 1000}),
            ]})
            return reverse

        with self.assertRaises(UserError), self.env.cr.savepoint(), \
                patch.object(type(invoice), '_reverse_moves', changed_reverse):
            self._reverse(invoice)
        self.assertFalse(invoice.reversion_id)
        self.assertGreater(invoice.amount_residual, 0)

    def test_webflor_date_and_credit_origin_labels(self):
        order = self.env['sale.order'].create({
            'partner_id': self.partner_a.id,
            'webflor_invoice_number': '67766',
            'webflor_invoice_date': '2026-10-03',
            'order_line': [Command.create({'product_id': self.product_a.id,
                                          'product_uom_qty': 1, 'price_unit': 100})],
        })
        invoice = self._invoice()
        invoice.button_draft()
        invoice.invoice_line_ids.sale_line_ids = order.order_line
        invoice.invoice_origin = order.name
        self.assertEqual(invoice.webflor_invoice_date, '03/10/2026')
        invoice.action_post()
        self.assertIn('03/10/2026', invoice._legalization_receivable_lines().name)
        other_order = order.copy({'webflor_invoice_number': '555555', 'webflor_invoice_date': '2026-10-04'})
        other = self._invoice(200)
        other.button_draft()
        other.invoice_line_ids.sale_line_ids = other_order.order_line
        other.invoice_origin = other_order.name
        other.action_post()
        self._reverse(invoice | other)
        accumulated = self._fe(invoice | other)
        self.assertIn('03/10/2026', ' '.join(accumulated._legalization_receivable_lines().mapped('name')))
        accumulated.action_post()
        credit = accumulated._reverse_moves([{'date': self.cutoff}])
        credit.invoice_line_ids.filtered(lambda line: bool(line.sale_line_ids & other_order.order_line)).unlink()
        label = credit._legalization_receivable_lines().name
        self.assertNotIn('555555', label)
        self.assertNotIn('04/10/2026', label)
        self.assertIn(order.name, label)
        self.assertIn(invoice.name, label)
        self.assertIn('67766', label)
        self.assertIn('03/10/2026', label)
        credit.invoice_line_ids.quantity = 0.5
        self.assertIn(invoice.name, credit._legalization_receivable_lines().name)
