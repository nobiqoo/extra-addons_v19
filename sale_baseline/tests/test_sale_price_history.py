# -*- coding: utf-8 -*-
from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged('post_install', '-at_install')
class TestSalePriceHistory(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= cls.env.ref('sales_team.group_sale_manager')
        cls.History = cls.env['sale.price.history']
        cls.salesman = cls._create_new_internal_user(
            login='ph_salesman', groups='base.group_user,sales_team.group_sale_salesman')
        cls.other_salesman = cls._create_new_internal_user(
            login='ph_other', groups='base.group_user,sales_team.group_sale_salesman')
        cls.manager = cls._create_new_internal_user(
            login='ph_manager', groups='base.group_user,sales_team.group_sale_salesman_all_leads')
        cls.customer = cls.env['res.partner'].create({
            'name': "Cliente Principal", 'is_company': True, 'user_id': cls.salesman.id})
        cls.branch = cls.env['res.partner'].create({
            'name': "Sucursal", 'parent_id': cls.customer.id, 'type': 'invoice'})
        cls.product = cls.env['product.product'].create({
            'name': "Cortina", 'default_code': 'REF-PH', 'list_price': 100.0,
            'invoice_policy': 'order', 'taxes_id': [Command.clear()]})

        cls.order = cls.env['sale.order'].create({
            'partner_id': cls.branch.id,
            'user_id': cls.salesman.id,
            'order_line': [Command.create({
                'product_id': cls.product.id, 'product_uom_qty': 10, 'price_unit': 100.0, 'discount': 10.0})],
        })
        cls.order.action_confirm()
        cls.invoice_so = cls.order._create_invoices()
        cls.invoice_so.write({'invoice_date': '2026-11-01', 'invoice_user_id': cls.salesman.id})
        cls.invoice_so.action_post()

        cls.invoice_no_so = cls._invoice('out_invoice', cls.branch, 5, 120.0, '2026-11-15', cls.other_salesman)
        cls.invoice_draft = cls._invoice('out_invoice', cls.customer, 2, 130.0, '2026-11-20', post=False)
        cls.refund = cls._invoice('out_refund', cls.customer, 1, 90.0, '2026-11-25')
        cls.env.flush_all()

    @classmethod
    def _invoice(cls, move_type, partner, qty, price, date, user=None, post=True):
        move = cls.env['account.move'].create({
            'move_type': move_type,
            'partner_id': partner.id,
            'invoice_date': date,
            'invoice_user_id': user.id if user else False,
            'invoice_line_ids': [Command.create({
                'product_id': cls.product.id, 'quantity': qty, 'price_unit': price, 'tax_ids': [Command.clear()]})],
        })
        if post:
            move.action_post()
        return move

    def _lines(self, user=None):
        history = self.History.with_user(user) if user else self.History
        return history.search([('product_id', '=', self.product.id)])

    def test_history_content(self):
        lines = self._lines()
        self.assertEqual(lines.move_id, self.invoice_so | self.invoice_no_so | self.refund,
                         "Solo facturas y notas crédito publicadas")
        line = lines.filtered(lambda l: l.move_id == self.invoice_so)
        self.assertRecordValues(line, [{
            'partner_id': self.customer.id,
            'invoice_partner_id': self.branch.id,
            'default_code': 'REF-PH',
            'order_id': self.order.id,
            'quantity': 10.0,
            'price_unit': 100.0,
            'discount': 10.0,
            'price_net': 90.0,
            'price_net_company': 90.0,
            'user_id': self.salesman.id,
        }])
        self.assertFalse(lines.filtered(lambda l: l.move_id == self.invoice_no_so).order_id)
        self.assertEqual(lines.filtered(lambda l: l.move_id == self.refund).move_type, 'out_refund')
        self.assertEqual(lines[0].move_id, self.refund, "De la más reciente a la más antigua")

    def test_action_from_order_line(self):
        action = self.order.order_line.action_open_price_history()
        self.assertEqual(action['target'], 'new')
        lines = self.History.search(action['domain'] + [('move_type', '=', 'out_invoice')])
        self.assertEqual(lines.move_id, self.invoice_so | self.invoice_no_so)

    def test_security(self):
        self.assertEqual(self._lines(self.salesman).move_id, self.invoice_so | self.invoice_no_so | self.refund,
                         "El comercial del cliente ve todas sus ventas")
        self.assertEqual(self._lines(self.other_salesman).move_id, self.invoice_no_so,
                         "Otro asesor solo ve las facturas donde es el asesor")
        self.assertEqual(len(self._lines(self.manager)), 3)

    def test_open_documents(self):
        line = self._lines(self.salesman).filtered(lambda l: l.move_id == self.invoice_so)
        self.assertEqual(line.action_open_move()['res_id'], self.invoice_so.id)
        self.assertEqual(line.action_open_order()['res_id'], self.order.id)
        line_other = self._lines(self.salesman).filtered(lambda l: l.move_id == self.invoice_no_so)
        with self.assertRaises(UserError):
            line_other.action_open_move()
        with self.assertRaises(UserError):
            line_other.action_open_order()
