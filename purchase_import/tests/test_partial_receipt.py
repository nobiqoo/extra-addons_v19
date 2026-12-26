# -*- coding: utf-8 -*-

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestPartialReceipt(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vendor = cls.env["res.partner"].create({"name": "Proveedor", "country_id": cls.env.ref("base.cn").id})
        cls.product = cls.env["product.product"].create({"name": "Tela", "is_storable": True})
        cls.incoterm = cls.env["account.incoterms"].search([], limit=1)
        cls.env.company.purchase_import_advanced = True
        cls.env.company.purchase_import_flow = "picking"
        cls.env.company.purchase_import_close_partial = False

    def _receive(self, picking, qty):
        picking.move_ids.write({"quantity": qty, "picked": True})
        picking.with_context(skip_backorder=True).button_validate()

    def _create_import(self, qty):
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id,
            "order_line": [Command.create({"product_id": self.product.id, "product_qty": qty, "price_unit": 4})],
        })
        order.button_confirm()
        imp = self.env["purchase.import"].create({
            "partner_id": self.vendor.id, "country_id": self.vendor.country_id.id,
            "incoterms_id": self.incoterm.id, "purchases_ids": [Command.set(order.ids)],
        })
        imp.action_confirm()
        return order, imp

    def test_import_flow_blocks_direct_receipt(self):
        self.env.company.purchase_import_flow = "import"
        order, imp = self._create_import(100)
        with self.assertRaises(UserError):
            self._receive(order.picking_ids, 100)
        order.picking_ids.move_ids.write({"quantity": 100, "picked": True})
        imp.action_validate()
        self.assertEqual(imp.state, "done")
        self.assertEqual(order.picking_ids.state, "done")

    def test_partial_receipts_keep_import_open(self):
        order, imp = self._create_import(700)

        self._receive(order.picking_ids, 250)
        self.assertEqual(imp.state, "partial")
        self.assertEqual(imp.receipt_qty_pending, 450)
        with self.assertRaises(UserError):
            imp.action_validate()

        backorder = order.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
        self.assertIn(backorder, imp.pickings_ids)
        self._receive(backorder, 450)
        self.assertEqual(imp.state, "done")
        self.assertEqual(imp.receipt_qty_pending, 0)

    def test_close_with_partial_setting(self):
        self.env.company.purchase_import_close_partial = True
        order, imp = self._create_import(100)
        self._receive(order.picking_ids, 40)
        self.assertEqual(imp.state, "partial")
        imp.action_validate()
        self.assertEqual(imp.state, "done")
        backorder = order.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))
        self.assertFalse(backorder.move_ids.purchase_import_id)

    def test_policy_off_uses_import_flow(self):
        """Sin las funciones avanzadas el flujo por recepción no aplica aunque esté elegido."""
        self.env.company.purchase_import_advanced = False
        order, imp = self._create_import(100)
        with self.assertRaises(UserError):
            self._receive(order.picking_ids, 100)
        order.picking_ids.move_ids.write({"quantity": 40, "picked": True})
        imp.with_context(skip_backorder=True).action_validate()
        # «Hecho» recibe lo digitado y cierra la importación: no existe la recepción parcial.
        self.assertEqual(imp.state, "done")
        self.assertEqual(order.picking_ids.filtered(lambda p: p.state == "done").move_ids.quantity, 40)
