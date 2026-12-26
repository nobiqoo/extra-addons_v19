# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestServiceQtyToInvoice(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env['res.partner'].create({'name': 'Proveedor de servicios'})
        cls.service = cls.env['product.product'].create({
            'name': 'Mensajería', 'type': 'service', 'purchase_method': 'purchase'})
        cls.order = cls.env['purchase.order'].create({
            'partner_id': cls.vendor.id,
            'order_line': [(0, 0, {'product_id': cls.service.id, 'product_qty': 3, 'price_unit': 1000})],
        })
        cls.order.button_confirm()
        cls.line = cls.order.order_line

    def _stale(self):
        """As an order approved before services were billed on the accepted quantity."""
        self.env.flush_all()
        self.env.cr.execute('UPDATE purchase_order_line SET qty_to_invoice = product_qty WHERE id = %s', [self.line.id])
        self.line.invalidate_recordset(['qty_to_invoice'])

    def test_recompute_stale_quantity_to_bill(self):
        self.assertEqual(self.line.qty_to_invoice, 0, 'nothing accepted, nothing to bill')
        self._stale()
        self.assertEqual(self.line.qty_to_invoice, 3)
        changed = self.env['purchase.order.line']._recompute_service_qty_to_invoice()
        self.assertEqual(changed, self.line)
        self.assertEqual(self.line.qty_to_invoice, 0)
        bill = self.env['account.move'].browse(self.order.action_create_invoice()['res_id'])
        self.assertFalse(bill.invoice_line_ids.filtered('quantity'), 'the bill takes no service not accepted')

    def test_recompute_keeps_accepted_quantity(self):
        acceptance = self.order.service_acceptance_ids
        acceptance.line_ids.qty_accepted = 2
        acceptance.action_validate()
        self.assertEqual(self.line.qty_to_invoice, 2)
        self._stale()
        self.env['purchase.order.line']._recompute_service_qty_to_invoice()
        self.assertEqual(self.line.qty_to_invoice, 2)
        self.assertFalse(self.env['purchase.order.line']._recompute_service_qty_to_invoice(), 'nothing left to change')
