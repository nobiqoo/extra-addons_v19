# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

SIDES = ('supplier', 'customer')


@tagged('post_install', '-at_install')
class TestVoucherUseCases(AccountTestInvoicingCommon):
    """ Casos de uso de account_voucher (HT13455): pagos, anticipos y cruces,
    para proveedor (CE) y cliente (RC). Cada caso usa un tercero nuevo para que
    «Calcular» solo encuentre sus propias partidas. """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Modulos opcionales que intervienen al confirmar (hr_expense_baseline)
        if 'hr.expense.advance' in cls.env:
            cls.env.user.group_ids |= cls.env.ref('hr.group_hr_user')
        cls.bank_journal = cls.company_data['default_journal_bank']
        cls.expense = cls.company_data['default_account_expense']
        cls.revenue = cls.company_data['default_account_revenue']
        cls.bank_journal.write({
            'voucher_debit_account_id': cls.revenue.id,
            'voucher_credit_account_id': cls.expense.id,
        })
        Account = cls.env['account.account']
        cls.advance_account = {
            'supplier': Account.create({
                'name': 'Anticipos a proveedores', 'code': '133005',
                'account_type': 'asset_receivable', 'reconcile': True}),
            'customer': Account.create({
                'name': 'Anticipos de clientes', 'code': '280505',
                'account_type': 'liability_payable', 'reconcile': True}),
        }
        cls.withholding_account = Account.create({
            'name': 'Retenciones', 'code': '135515', 'account_type': 'asset_current'})
        cls._partner_seq = 0

    # ------------------------------------------------------------------ helpers
    def _partner(self):
        type(self)._partner_seq += 1
        return self.env['res.partner'].create({'name': 'Tercero %s' % self._partner_seq})

    def _invoice(self, side, partner, amount, refund=False, currency=None):
        move_type = {
            ('supplier', False): 'in_invoice', ('supplier', True): 'in_refund',
            ('customer', False): 'out_invoice', ('customer', True): 'out_refund',
        }[(side, refund)]
        return self.init_invoice(move_type, partner=partner, amounts=[amount], taxes=[],
                                 post=True, currency=currency)

    def _partner_account(self, side, partner):
        return (partner.property_account_payable_id if side == 'supplier'
                else partner.property_account_receivable_id)

    def _voucher(self, side, partner, vtype, amount, **vals):
        values = {
            'partner_type': side,
            'partner_id': partner.id,
            'journal_id': self.bank_journal.id,
            'voucher_type': vtype,
            'amount': amount,
            'account_id': (self.advance_account[side] if vtype == 'advance'
                           else self._partner_account(side, partner)).id,
        }
        if 'authorization_number' in self.env['account.voucher']._fields:
            # account_payment_authorization_reconcile lo exige en recibos de cliente
            values['authorization_number'] = 'AUT-%s' % partner.id
        values.update(vals)
        return self.env['account.voucher'].create(values)

    def _posted(self, voucher):
        voucher.action_post()
        self.assertEqual(voucher.state, 'posted')
        return voucher

    def _assert_balanced(self, voucher, total):
        lines = voucher.move_id.line_ids
        self.assertEqual(voucher.move_id.state, 'posted')
        self.assertAlmostEqual(sum(lines.mapped('debit')), total, places=2)
        self.assertAlmostEqual(sum(lines.mapped('credit')), total, places=2)

    def _bank_line(self, voucher):
        return voucher.move_id.line_ids.sorted('id')[:1]

    def _lines_on(self, voucher, account):
        return voucher.move_id.line_ids.filtered(lambda l: l.account_id == account)

    def _paid(self, invoice):
        self.assertIn(invoice.payment_state, ('paid', 'in_payment'))

    # -------------------------------------------------------------------- Pagos
    def test_01_full_payment(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 1000.0)
                voucher.compute_line_ids()
                self.assertEqual(voucher.writeoff_amount, 0.0)
                self._posted(voucher)
                self._assert_balanced(voucher, 1000.0)
                self.assertEqual(self._bank_line(voucher).balance,
                                 -1000.0 if side == 'supplier' else 1000.0)
                self._paid(invoice)

    def test_02_partial_payment(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 400.0)
                voucher.compute_line_ids()
                self.assertEqual(voucher.line_passive_ids.amount, 400.0)
                self._posted(voucher)
                self._assert_balanced(voucher, 400.0)
                self.assertEqual(invoice.payment_state, 'partial')
                self.assertEqual(invoice.amount_residual, 600.0)

    def test_03_several_invoices(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoices = (self._invoice(side, partner, 300.0)
                            | self._invoice(side, partner, 700.0))
                voucher = self._voucher(side, partner, 'voucher', 1000.0)
                voucher.compute_line_ids()
                self.assertEqual(len(voucher.line_passive_ids), 2)
                self._posted(voucher)
                self._assert_balanced(voucher, 1000.0)
                for invoice in invoices:
                    self._paid(invoice)

    def test_04_payment_with_credit_note(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoice = self._invoice(side, partner, 1000.0)
                refund = self._invoice(side, partner, 200.0, refund=True)
                voucher = self._voucher(side, partner, 'voucher', 800.0)
                voucher.compute_line_ids()
                self.assertEqual(voucher.amount_active, 200.0)
                self.assertEqual(voucher.amount_passive, 1000.0)
                self.assertEqual(voucher.writeoff_amount, 0.0)
                self._posted(voucher)
                self._assert_balanced(voucher, 1000.0)
                self._paid(invoice)
                self.assertEqual(refund.amount_residual, 0.0)

    def test_05_overpayment_kept_open(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 1200.0)
                voucher.compute_line_ids()
                self.assertEqual(voucher.writeoff_amount, 200.0)
                self._posted(voucher)
                self._assert_balanced(voucher, 1200.0)
                self._paid(invoice)
                open_line = self._lines_on(voucher, voucher.account_id).filtered(
                    lambda l: not l.reconciled)
                # Saldo a favor del tercero: debito en CxP / credito en CxC
                self.assertEqual(open_line.balance, 200.0 if side == 'supplier' else -200.0)

    def test_06_payment_with_withholding(self):
        """ Paga 970 de una factura de 1.000 y concilia 30 de retencion. """
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 970.0)
                voucher.compute_line_ids()
                voucher.line_passive_ids.write({'amount': 1000.0, 'reconcile': True})
                self.assertEqual(voucher.writeoff_amount, -30.0)
                voucher.write({
                    'writeoff_option': 'with_writeoff',
                    'line_reconcile_ids': [Command.create({
                        'account_id': self.withholding_account.id,
                        'comment': 'Retencion', 'amount': -30.0,
                    })],
                })
                self._posted(voucher)
                self._assert_balanced(voucher, 1000.0)
                self._paid(invoice)
                withholding = self._lines_on(voucher, self.withholding_account)
                # Proveedor: retencion por pagar (credito); cliente: anticipo de impuesto (debito)
                self.assertEqual(withholding.balance, -30.0 if side == 'supplier' else 30.0)

    def test_07_reconcile_option_requires_full_allocation(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 1200.0,
                                        writeoff_option='with_writeoff')
                voucher.compute_line_ids()
                with self.assertRaises(ValidationError):
                    voucher.action_post()

    # ---------------------------------------------------------------- Anticipos
    def test_08_advance_then_applied_in_payment(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                advance = self._posted(self._voucher(side, partner, 'advance', 300.0))
                self._assert_balanced(advance, 300.0)
                advance_line = self._lines_on(advance, self.advance_account[side])
                self.assertEqual(advance_line.balance, 300.0 if side == 'supplier' else -300.0)

                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 700.0)
                voucher.compute_line_ids()
                self.assertEqual(voucher.amount_active, 300.0)
                self.assertEqual(voucher.writeoff_amount, 0.0)
                self._posted(voucher)
                self._assert_balanced(voucher, 1000.0)
                self._paid(invoice)
                self.assertTrue(advance_line.reconciled)

    def test_09_advance_and_exact_cross(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._posted(self._voucher(side, partner, 'advance', 1000.0))
                invoice = self._invoice(side, partner, 1000.0)
                cross = self._voucher(side, partner, 'cross', 0.0, writeoff_option='with_writeoff')
                cross.compute_line_ids()
                self.assertEqual(cross.writeoff_amount, 0.0)
                self._posted(cross)
                self._assert_balanced(cross, 1000.0)
                self.assertFalse(cross.line_reconcile_ids)
                self._paid(invoice)

    # ------------------------------------------------------------------- Cruces
    def test_10_cross_positive_difference(self):
        """ Anticipo 1.050 contra factura 1.000: ajuste automatico de 50. """
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._posted(self._voucher(side, partner, 'advance', 1050.0))
                invoice = self._invoice(side, partner, 1000.0)
                cross = self._voucher(side, partner, 'cross', 0.0, writeoff_option='with_writeoff')
                cross.compute_line_ids()
                self.assertEqual(cross.writeoff_amount, 50.0)
                self._posted(cross)
                self.assertEqual(cross.amount_reconcile, 50.0)
                self._assert_balanced(cross, 1050.0)
                self._paid(invoice)
                doc_line = cross.move_id.line_ids.filtered(
                    lambda l: l.voucher_line_id.move_id == invoice)
                self.assertEqual(abs(doc_line.balance), 1000.0)

    def test_11_cross_negative_difference(self):
        """ Anticipo 800, factura 1.000 aplicada completa: ajuste de -200. """
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._posted(self._voucher(side, partner, 'advance', 800.0))
                invoice = self._invoice(side, partner, 1000.0)
                cross = self._voucher(side, partner, 'cross', 0.0, writeoff_option='with_writeoff')
                cross.compute_line_ids()
                cross.line_passive_ids.write({'amount': 1000.0, 'reconcile': True})
                self.assertEqual(cross.writeoff_amount, -200.0)
                self._posted(cross)
                self.assertEqual(cross.amount_reconcile, -200.0)
                self._assert_balanced(cross, 1000.0)
                self._paid(invoice)

    def test_12_cross_user_adjustment_completed(self):
        """ El usuario reparte 20 de 50; el sistema completa solo los 30 que faltan. """
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._posted(self._voucher(side, partner, 'advance', 1050.0))
                self._invoice(side, partner, 1000.0)
                cross = self._voucher(side, partner, 'cross', 0.0, writeoff_option='with_writeoff')
                cross.compute_line_ids()
                cross.write({'line_reconcile_ids': [Command.create({
                    'account_id': self.withholding_account.id,
                    'comment': 'Ajuste usuario', 'amount': 20.0,
                })]})
                self._posted(cross)
                self.assertEqual(sorted(cross.line_reconcile_ids.mapped('amount')), [20.0, 30.0])
                self._assert_balanced(cross, 1050.0)

    # ------------------------------------------------------------ Cambio de tipo
    def test_13_payment_switched_to_advance(self):
        """ Casos CE00786 (proveedor) y RC00791 (cliente). """
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._posted(self._voucher(side, partner, 'advance', 300.0))
                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 500.0)
                voucher.compute_line_ids()
                voucher.write({'voucher_type': 'advance',
                               'account_id': self.advance_account[side].id})
                self.assertFalse(voucher.line_active_ids | voucher.line_passive_ids)
                self._posted(voucher)
                self._assert_balanced(voucher, 500.0)
                self.assertEqual(abs(self._bank_line(voucher).balance), 500.0)
                self.assertEqual(invoice.payment_state, 'not_paid')

    def test_14_payment_switched_to_cross(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._posted(self._voucher(side, partner, 'advance', 1000.0))
                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 1000.0)
                voucher.write({'voucher_type': 'cross', 'writeoff_option': 'with_writeoff'})
                self.assertEqual(voucher.amount, 0.0)
                voucher.compute_line_ids()
                self._posted(voucher)
                self._assert_balanced(voucher, 1000.0)
                bank_account = voucher.get_journal_account()
                self.assertFalse(self._lines_on(voucher, bank_account))
                self._paid(invoice)

    # ------------------------------------------------------ Ciclo de vida y UI
    def test_15_cancel_reset_and_repost(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 1000.0)
                voucher.compute_line_ids()
                self._posted(voucher)
                first_move = voucher.move_id
                voucher.action_cancel()
                self.assertEqual(voucher.state, 'cancel')
                self.assertEqual(first_move.state, 'cancel')
                self.assertEqual(invoice.payment_state, 'not_paid')
                voucher.action_draft()
                self.assertFalse(voucher.move_id)
                self._posted(voucher)
                self.assertNotEqual(voucher.move_id, first_move)
                self._assert_balanced(voucher, 1000.0)
                self._paid(invoice)

    def test_16_register_from_invoice_wizard(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                inv1 = self._invoice(side, partner, 400.0)
                inv2 = self._invoice(side, partner, 600.0)
                # Una factura, valor digitado
                wizard = self.env['account.voucher.wizard'].with_context(
                    active_model='account.move', active_ids=inv1.ids,
                ).create({'journal_id': self.bank_journal.id, 'amount': 400.0})
                wizard.button_create_voucher()
                self._paid(inv1)
                # Varias facturas: un comprobante por factura, por su saldo
                inv3 = self._invoice(side, partner, 250.0)
                wizard = self.env['account.voucher.wizard'].with_context(
                    active_model='account.move', active_ids=(inv2 | inv3).ids,
                ).create({'journal_id': self.bank_journal.id, 'active_bool': True})
                wizard.button_create_voucher()
                self._paid(inv2)
                self._paid(inv3)

    def test_17_zero_value_buttons(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._invoice(side, partner, 300.0)
                self._invoice(side, partner, 700.0)
                voucher = self._voucher(side, partner, 'voucher', 300.0)
                voucher.compute_line_ids()
                self.assertEqual(len(voucher.line_passive_ids), 2)
                voucher.button_line_unlink()  # quita la que quedo en 0
                self.assertEqual(len(voucher.line_passive_ids), 1)
                voucher.button_line_amount()  # deja todo en 0
                self.assertEqual(voucher.amount_passive, 0.0)
                self.assertEqual(voucher.writeoff_amount, 300.0)

    def test_18_foreign_currency_rounding(self):
        """ Tres facturas en EUR con TRM 3,33: cada apunte redondea un centavo;
        el cuadre de redondeo debe seguir funcionando. """
        eur = self.setup_other_currency('EUR', rates=[('1900-01-01', 0.3)])
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoices = self.env['account.move']
                for _i in range(3):
                    invoices |= self._invoice(side, partner, 100.01, currency=eur)
                voucher = self._voucher(side, partner, 'voucher', 300.03, currency_id=eur.id)
                voucher.compute_line_ids()
                self.assertAlmostEqual(voucher.writeoff_amount, 0.0, places=2)
                self._posted(voucher)
                lines = voucher.move_id.line_ids
                self.assertAlmostEqual(sum(lines.mapped('debit')),
                                       sum(lines.mapped('credit')), places=2)
                for invoice in invoices:
                    self.assertAlmostEqual(invoice.amount_residual, 0.0, places=2)

    def test_19_transient_account_in_payment_state(self):
        self.env.company.use_transient_account = True
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                invoice = self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 1000.0)
                voucher.compute_line_ids()
                self._posted(voucher)
                self.assertEqual(invoice.payment_state, 'in_payment')

    def test_20_reports_render(self):
        for side in SIDES:
            with self.subTest(side=side):
                partner = self._partner()
                self._invoice(side, partner, 1000.0)
                voucher = self._voucher(side, partner, 'voucher', 1000.0)
                voucher.compute_line_ids()
                self._posted(voucher)
                report = ('account_voucher.report_account_voucher_supplier' if side == 'supplier'
                          else 'account_voucher.report_account_voucher_customer')
                html, _fmt = self.env['ir.actions.report']._render_qweb_html(report, voucher.ids)
                self.assertIn(voucher.name.encode(), html)
                self.assertTrue(voucher.action_voucher_send())

    # ----------------------------------------------- Cruce automatico de ventas
    def _sale_flow(self, advance_amount):
        self.env.user.group_ids |= self.env.ref('sales_team.group_sale_manager')
        company = self.env.company
        company.write({
            'active_payment_advance': True,
            'journal_id': self.company_data['default_journal_misc'].id,
            'voucher_account_id': self.revenue.id,
        })
        partner = self._partner()
        advance = self._posted(self._voucher('customer', partner, 'advance', advance_amount))
        self.product_a.invoice_policy = 'order'
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({
                'product_id': self.product_a.id, 'product_uom_qty': 1,
                'price_unit': 1000.0, 'tax_ids': [Command.clear()],
            })],
        })
        order.account_voucher_ids = advance
        order.action_confirm()
        invoice = order._create_invoices()
        invoice.action_post()
        cross = self.env['account.voucher'].search(
            [('partner_id', '=', partner.id), ('voucher_type', '=', 'cross')])
        return invoice, cross

    def test_21_sale_invoice_auto_cross_exact(self):
        invoice, cross = self._sale_flow(1000.0)
        self.assertEqual(len(cross), 1)
        self.assertEqual(cross.state, 'posted')
        self._assert_balanced(cross, 1000.0)
        self._paid(invoice)

    def test_22_sale_invoice_auto_cross_with_difference(self):
        invoice, cross = self._sale_flow(1200.0)
        self.assertEqual(cross.state, 'posted')
        self.assertEqual(cross.writeoff_amount, 200.0)
        self._assert_balanced(cross, 1200.0)
        self._paid(invoice)
        self.assertEqual(self._lines_on(cross, self.revenue).balance, -200.0)
