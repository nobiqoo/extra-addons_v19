# -*- coding: utf-8 -*-
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestVoucherTypeRules(AccountTestInvoicingCommon):
    """ Reglas de cada tipo de comprobante (HT13455).

    - Pago: dinero + partidas a favor - documentos; el resto se deja abierto o
      se concilia contra ajustes.
    - Anticipo: todo el dinero a la cuenta de anticipos; no aplica documentos.
    - Cruce: compensa partidas sin mover dinero.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Modulos opcionales que intervienen al confirmar (hr_expense_baseline)
        if 'hr.expense.advance' in cls.env:
            cls.env.user.group_ids |= cls.env.ref('hr.group_hr_user')
        cls.bank_journal = cls.company_data['default_journal_bank']
        cls.bank_journal.write({
            'voucher_debit_account_id': cls.company_data['default_account_revenue'].id,
            'voucher_credit_account_id': cls.company_data['default_account_expense'].id,
        })
        cls.advance_account = cls.env['account.account'].create({
            'name': 'Anticipos a proveedores',
            'code': '133005',
            'account_type': 'asset_receivable',
            'reconcile': True,
        })
        cls.supplier = cls.partner_a

    def _supplier_invoice(self, amount):
        return self.init_invoice(
            'in_invoice', partner=self.supplier, amounts=[amount], taxes=[], post=True)

    def _voucher(self, voucher_type, amount, **vals):
        values = {
            'partner_type': 'supplier',
            'partner_id': self.supplier.id,
            'journal_id': self.bank_journal.id,
            'voucher_type': voucher_type,
            'amount': amount,
        }
        if voucher_type == 'advance':
            values['account_id'] = self.advance_account.id
        if 'authorization_number' in self.env['account.voucher']._fields:
            values['authorization_number'] = 'AUT-1'
        values.update(vals)
        return self.env['account.voucher'].create(values)

    def _posted_advance(self, amount):
        advance = self._voucher('advance', amount)
        advance.action_post()
        return advance

    def _move_totals(self, voucher):
        lines = voucher.move_id.line_ids
        return sum(lines.mapped('debit')), sum(lines.mapped('credit'))

    def test_advance_after_compute_ignores_documents(self):
        """ Caso CE00786: se calcula como Pago y se confirma como Anticipo. """
        self._supplier_invoice(1000.0)
        self._posted_advance(300.0)
        voucher = self._voucher('voucher', 500.0)
        voucher.compute_line_ids()
        self.assertTrue(voucher.line_active_ids and voucher.line_passive_ids)

        voucher.write({'voucher_type': 'advance', 'account_id': self.advance_account.id})
        self.assertFalse(voucher.line_active_ids | voucher.line_passive_ids)
        self.assertEqual(voucher.writeoff_amount, 500.0)

        voucher.action_post()
        self.assertEqual(self._move_totals(voucher), (500.0, 500.0))
        advance_line = voucher.move_id.line_ids.filtered(
            lambda l: l.account_id == self.advance_account)
        self.assertEqual(advance_line.debit, 500.0)

    def test_advance_with_leftover_lines_posts_only_its_amount(self):
        """ Datos previos al arreglo: lineas que quedaron pegadas a un anticipo. """
        invoice = self._supplier_invoice(1000.0)
        voucher = self._voucher('advance', 500.0)
        payable = invoice.line_ids.filtered(
            lambda l: l.account_id.account_type == 'liability_payable')
        self.env['account.voucher.line'].create({
            'voucher_passive_id': voucher.id,
            'move_line_id': payable.id,
            'account_id': payable.account_id.id,
            'amount': 1000.0,
            'amount_unreconciled': 1000.0,
            'line_type': 'credit',
        })
        self.assertEqual(voucher.writeoff_amount, 500.0)

        voucher.action_post()
        self.assertFalse(voucher.line_passive_ids)
        self.assertEqual(self._move_totals(voucher), (500.0, 500.0))
        self.assertEqual(invoice.payment_state, 'not_paid')

    def test_compute_lines_refused_on_advance(self):
        voucher = self._voucher('advance', 500.0)
        with self.assertRaises(UserError):
            voucher.compute_line_ids()

    def test_cross_moves_no_money(self):
        voucher = self._voucher('voucher', 500.0)
        voucher.write({'voucher_type': 'cross'})
        self.assertEqual(voucher.amount, 0.0)

    def test_supplier_cross_auto_writeoff_sign(self):
        """ Cruce de proveedor: anticipo 1.050 contra factura 1.000; el ajuste
        automatico de 50 debe ir al debito sin inflar la factura. """
        invoice = self._supplier_invoice(1000.0)
        self._posted_advance(1050.0)
        cross = self._voucher('cross', 0.0, writeoff_option='with_writeoff')
        cross.compute_line_ids()
        self.assertEqual(cross.writeoff_amount, 50.0)

        cross.action_post()
        self.assertEqual(cross.amount_reconcile, 50.0)
        self.assertEqual(self._move_totals(cross), (1050.0, 1050.0))
        lines = cross.move_id.line_ids
        payable = lines.filtered(lambda l: l.account_id.account_type == 'liability_payable')
        self.assertEqual(payable.debit, 1000.0)
        writeoff = lines.filtered(
            lambda l: l.account_id == self.company_data['default_account_expense'])
        self.assertEqual((writeoff.debit, writeoff.credit), (50.0, 0.0))
        self.assertEqual(invoice.payment_state, 'paid')

    def test_payment_still_pays_invoice(self):
        """ Regresion: el Pago normal no cambia. """
        invoice = self._supplier_invoice(1000.0)
        voucher = self._voucher('voucher', 1000.0)
        voucher.compute_line_ids()
        self.assertEqual(voucher.writeoff_amount, 0.0)
        voucher.action_post()
        self.assertEqual(self._move_totals(voucher), (1000.0, 1000.0))
        self.assertIn(invoice.payment_state, ('paid', 'in_payment'))

    def test_balance_only_absorbs_rounding(self):
        voucher = self._voucher('voucher', 100.0)
        expense = self.company_data['default_account_expense']
        bank = self.bank_journal.default_account_id

        def unbalanced_move(debit, credit):
            return self.env['account.move'].with_context(check_move_validity=False).create({
                'move_type': 'entry',
                'journal_id': self.bank_journal.id,
                'line_ids': [
                    (0, 0, {'account_id': expense.id, 'debit': debit, 'credit': 0.0}),
                    (0, 0, {'account_id': bank.id, 'debit': 0.0, 'credit': credit}),
                ],
            })

        move = unbalanced_move(100.01, 100.0)
        voucher._balance_move_rounding(move)
        self.assertEqual(sum(move.line_ids.mapped('credit')), 100.01)

        with self.assertRaises(ValidationError):
            voucher._balance_move_rounding(unbalanced_move(130.0, 100.0))
