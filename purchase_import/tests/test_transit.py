# -*- coding: utf-8 -*-

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestPurchaseImportTransit(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        if not env["account.journal"].search([("type", "=", "purchase"), ("company_id", "=", cls.company.id)], limit=1):
            # Base sin plan contable (instalación limpia): se carga el genérico para las pruebas.
            env["account.chart.template"].try_loading("generic_coa", company=cls.company, install_demo=False)
        cls.company.purchase_import_advanced = True
        if "purchase_import_flow" in cls.company._fields:
            cls.company.purchase_import_flow = "picking"
        cls.foreign = env.ref("base.EUR") if cls.company.currency_id == env.ref("base.USD") else env.ref("base.USD")
        cls.foreign.active = True
        Rate = env["res.currency.rate"]
        Rate.search([("currency_id", "=", cls.foreign.id), ("company_id", "=", cls.company.id)]).unlink()
        for date, rate in (("2026-10-01", 3200), ("2026-10-22", 3250)):
            Rate.create({
                "currency_id": cls.foreign.id, "name": date, "rate": 1.0 / rate, "company_id": cls.company.id,
            })
        Account = env["account.account"]
        cls.a_stock = Account.create({"code": "T143501", "name": "Inventario", "account_type": "asset_current"})
        cls.a_transit = Account.create({"code": "T146505", "name": "Mercancía en tránsito",
                                        "account_type": "asset_current", "reconcile": True})
        cls.a_cost = Account.create({"code": "T146510", "name": "Gastos en tránsito", "account_type": "asset_current"})
        cls.a_payable = Account.create({"code": "T221005", "name": "Proveedores exterior",
                                        "account_type": "liability_payable", "reconcile": True})
        cls.a_cogs = Account.create({"code": "T613505", "name": "Costo de ventas", "account_type": "expense"})
        cls.journal = env["account.journal"].create({"name": "Tránsito", "code": "TTRN", "type": "general"})
        Journal = env["account.journal"]
        if "sequence_id" in Journal._fields:
            # Con localización Arthome (account_journal_sequence) cada diario numera con su secuencia.
            for journal in Journal.search([("company_id", "=", cls.company.id)]):
                for field in ("sequence_id", "refund_sequence_id"):
                    if not journal[field]:
                        journal[field] = env["ir.sequence"].create({
                            "name": "%s %s" % (journal.code, field), "padding": 5,
                            "prefix": "%s%s/" % (journal.code, "R" if field == "refund_sequence_id" else ""),
                        })
        categ = env["product.category"].create({
            "name": "Importados", "property_valuation": "real_time", "property_cost_method": "average",
            "property_stock_valuation_account_id": cls.a_stock.id,
            "property_account_expense_categ_id": cls.a_cogs.id,
        })
        Product = env["product.product"]
        cls.uom_m = env.ref("uom.product_uom_meter")
        cls.tela_a = Product.create({"name": "Tela A", "is_storable": True, "categ_id": categ.id, "uom_id": cls.uom_m.id})
        cls.tela_b = Product.create({"name": "Tela B", "is_storable": True, "categ_id": categ.id})
        cls.insumo_c = Product.create({"name": "Insumo C", "is_storable": True, "categ_id": categ.id})
        cls.freight = Product.create({
            "name": "Flete", "type": "service", "landed_cost_ok": True, "import_type": "freight",
            "property_account_expense_id": cls.a_cost.id,
        })
        cls.insurance = Product.create({
            "name": "Seguro", "type": "service", "landed_cost_ok": True, "import_type": "insurance",
            "property_account_expense_id": cls.a_cost.id,
        })
        cls.vendor = env["res.partner"].create({
            "name": "Proveedor exterior", "property_account_payable_id": cls.a_payable.id,
            "country_id": env.ref("base.cn").id,
        })
        cls.agent = env["res.partner"].create({"name": "Agente de carga", "property_account_payable_id": cls.a_payable.id})
        cls.import_type = env["purchase.import.type"].create({
            "name": "Marítima", "transit_control": True, "transit_account_id": cls.a_transit.id,
            "transit_cost_account_id": cls.a_cost.id, "transit_journal_id": cls.journal.id,
        })
        cls.incoterm = env["account.incoterms"].search([], limit=1) or env["account.incoterms"].create(
            {"name": "FOB", "code": "FOB"})

    # ------------------------------------------------------------------ helpers

    def _po(self, product, qty, price, uom=None):
        line = {"product_id": product.id, "product_qty": qty, "price_unit": price}
        if uom:
            line["product_uom_id"] = uom.id
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id,
            "order_line": [Command.create(line)],
        })
        order.button_confirm()
        return order

    def _import(self, orders, cost_type="by_quantity"):
        record = self.env["purchase.import"].create({
            "partner_id": self.vendor.id, "country_id": self.vendor.country_id.id,
            "currency_id": self.foreign.id, "incoterms_id": self.incoterm.id,
            "type_id": self.import_type.id, "cost_type": cost_type,
            "purchases_ids": [Command.set(orders.ids)],
        })
        record.action_confirm()
        return record

    def _bill(self, orders, date, qty=None):
        action = orders.action_create_invoice()
        bill = self.env["account.move"].browse(action["res_id"]) if action.get("res_id") \
            else self.env["account.move"].search(action["domain"])
        bill.write({"invoice_date": date, "date": date})
        for line in bill.invoice_line_ids:
            line.quantity = (qty or {}).get(line.product_id, line.purchase_line_id.product_qty)
        bill.action_post()
        return bill

    def _cost_bill(self, import_rec, lines, date):
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.agent.id, "invoice_date": date, "date": date,
            "currency_id": self.company.currency_id.id, "imports_ids": [Command.set(import_rec.ids)],
            "invoice_line_ids": [Command.create({
                "product_id": product.id, "quantity": 1, "price_unit": amount, "tax_ids": [],
                "is_landed_costs_line": True,
            }) for product, amount in lines],
        })
        bill.action_post()
        return bill

    def _receive(self, picking, qtys):
        for move in picking.move_ids:
            move.quantity = qtys.get(move.product_id, 0.0)
            move.picked = True
        picking.with_context(skip_backorder=True, from_import=True).button_validate()

    def _pending_picking(self, orders):
        return orders.picking_ids.filtered(lambda p: p.state not in ("done", "cancel"))

    def _balance(self, account):
        lines = self.env["account.move.line"].search([
            ("account_id", "=", account.id), ("parent_state", "=", "posted"),
        ])
        return sum(lines.mapped("balance"))

    # -------------------------------------------------------------------- tests

    def test_01_pi0002_example(self):
        """Los cinco eventos del ejemplo PI0002 del documento."""
        p45, p46, p47 = self._po(self.tela_a, 500, 15), self._po(self.tela_b, 1000, 4), self._po(self.insumo_c, 200, 10)
        imp = self._import(p45 | p46 | p47)

        fx1 = self._bill(p45 | p46, "2026-10-14")
        move = fx1.transit_line_ids.move_id
        self.assertEqual(len(move), 1)
        self.assertEqual(move.ref, "TRN/%s/%s" % (imp.name, fx1.name))
        debits = move.line_ids.filtered(lambda l: l.account_id == self.a_transit)
        self.assertEqual(sorted(debits.mapped("debit")), [12800000.0, 24000000.0])
        self.assertEqual(sum(move.line_ids.filtered(lambda l: l.account_id == self.a_stock).mapped("credit")), 36800000.0)
        # El asiento nativo de la factura no cambia: 1435 contra proveedores.
        self.assertEqual(sum(fx1.line_ids.filtered(lambda l: l.account_id == self.a_stock).mapped("balance")), 36800000.0)
        self.assertEqual(imp.transit_state, "transit")

        self._receive(p47.picking_ids, {self.insumo_c: 50})
        self.assertFalse(imp.transit_release_ids)
        # Llegó antes que su factura: queda como recibido sin factura (Db 1435 / Cr 1465).
        self.assertEqual(imp.transit_received_line_ids.quantity, 50)

        fx2 = self._bill(p47, "2026-10-22", {self.insumo_c: 200})
        line_c = fx2.transit_line_ids
        self.assertEqual(line_c.quantity, 150)
        self.assertEqual(line_c.amount, 4875000.0)
        self.assertEqual(imp.transit_received_line_ids.state, "released")
        self.assertTrue(fx2.transit_release_ids)

        picking = p45.picking_ids
        p46.picking_ids.move_ids.write({"picking_id": picking.id})
        self._receive(picking, {self.tela_a: 300, self.tela_b: 1000})
        release_move = imp.transit_release_ids.filtered(lambda r: r.picking_id == picking).move_id
        self.assertEqual(len(release_move), 1)
        self.assertEqual(sum(release_move.line_ids.mapped("debit")), 27200000.0)
        self.assertEqual(imp.transit_amount_pending, 14475000.0)
        self.assertEqual(imp.transit_state, "partial")
        line_a = imp.transit_line_ids.filtered(lambda l: l.product_id == self.tela_a)
        self.assertEqual((line_a.qty_pending, line_a.amount_pending, line_a.state), (200, 9600000.0, "partial"))

        backorder = self._pending_picking(p45)
        self._pending_picking(p47).move_ids.write({"picking_id": backorder.id})
        self._receive(backorder, {self.tela_a: 200, self.insumo_c: 150})
        self.assertEqual(imp.transit_state, "released")
        self.assertEqual(imp.transit_amount_pending, 0.0)
        self.assertAlmostEqual(self._balance(self.a_transit), 0.0)
        transit_amls = self.env["account.move.line"].search([("account_id", "=", self.a_transit.id)])
        self.assertTrue(all(transit_amls.mapped("reconciled")))

    def test_02_freight_and_insurance(self):
        """HU-07: 3.680.000 en 146510; en modalidad Directa cada recepción toma su porción."""
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14")
        cost_bill = self._cost_bill(imp, [(self.freight, 3200000), (self.insurance, 480000)], "2026-10-15")
        self.assertEqual(imp.transit_cost_amount, 3680000.0)
        with self.assertRaises(UserError):
            cost_bill.button_create_landed_costs()

        self._receive(order.picking_ids, {self.tela_a: 300})
        landed = imp.transit_release_ids.landed_cost_id
        self.assertEqual(landed.state, "done")
        self.assertAlmostEqual(landed.amount_total, 2208000.0)
        self.assertAlmostEqual(self._balance(self.a_cost), 1472000.0)
        self.assertAlmostEqual(self.tela_a.standard_price, 48000 + 3680000 / 500)
        backorder = self._pending_picking(order)
        self._receive(backorder, {self.tela_a: 200})
        self.assertAlmostEqual(self._landed_for(imp, backorder).amount_total, 1472000.0)
        self.assertAlmostEqual(self._balance(self.a_cost), 0.0)
        self.assertAlmostEqual(self.tela_a.standard_price, 48000 + 3680000 / 500)
        self.assertEqual(imp.transit_state, "released")

    def test_03_invoice_reset_and_refund(self):
        """HU-05: borrador sin liberaciones, nota crédito parcial y bloqueo con liberaciones."""
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        bill = self._bill(order, "2026-10-14")
        bill.button_draft()
        self.assertEqual(bill.transit_line_ids.state, "cancel")
        self.assertAlmostEqual(self._balance(self.a_transit), 0.0)
        bill.action_post()

        refund = bill._reverse_moves([{"invoice_date": "2026-10-16", "date": "2026-10-16"}])
        refund.invoice_line_ids.quantity = 100
        refund.action_post()
        self.assertAlmostEqual(imp.transit_amount_pending, 19200000.0)
        self.assertAlmostEqual(self._balance(self.a_transit), 19200000.0)

        self._receive(order.picking_ids, {self.tela_a: 450})
        self.assertAlmostEqual(imp.transit_amount_pending, 0.0)
        # Las 50 m recibidas de más quedan como recibido sin factura.
        excess = imp.transit_received_line_ids
        self.assertEqual(excess.quantity, 50)
        self.assertAlmostEqual(self._balance(self.a_transit), -excess.amount)
        with self.assertRaises(UserError):
            bill.button_draft()

    def test_04_purchase_uom_conversion(self):
        """Compra en rollos de 50 m: la cantidad en tránsito queda en metros."""
        roll = self.env["uom.uom"].create({"name": "Rollo 50 m", "relative_factor": 50, "relative_uom_id": self.uom_m.id})
        order = self._po(self.tela_a, 10, 750, uom=roll)
        imp = self._import(order)
        self._bill(order, "2026-10-14")
        line = imp.transit_line_ids
        self.assertEqual(line.product_uom_id, self.uom_m)
        self.assertEqual(line.quantity, 500)
        self.assertAlmostEqual(line.price_unit, 48000.0)
        move = order.picking_ids.move_ids
        self._receive(order.picking_ids, {self.tela_a: roll._compute_quantity(4, move.product_uom)})
        self.assertEqual(line.qty_released, 200)
        self.assertAlmostEqual(line.amount_pending, 14400000.0)

    def test_05_policy_and_config(self):
        with self.assertRaises(ValidationError):
            self.import_type.transit_account_id = self.a_stock
        self.import_type.transit_account_id = self.a_transit

        self.import_type.with_context(transit_policy_confirmed=True).transit_policy = "control"
        order = self._po(self.insumo_c, 100, 10)
        imp = self._import(order)
        bill = self._bill(order, "2026-10-14")
        self.assertEqual(bill.transit_line_ids.policy, "control")
        self.assertFalse(bill.transit_line_ids.move_id)
        with self.assertRaises(UserError):
            self.import_type.transit_policy = "auto"
        wizard = self.env["purchase.import.transit.policy.wizard"].create({
            "import_type_id": self.import_type.id, "new_policy": "auto",
        })
        self.assertAlmostEqual(wizard.pending_amount, 3200000.0)
        wizard.action_confirm()
        self.assertEqual(self.import_type.transit_policy, "auto")
        # Las líneas creadas en "Solo control" siguen sin asientos.
        self._receive(order.picking_ids, {self.insumo_c: 100})
        self.assertEqual(imp.transit_state, "released")
        self.assertFalse(imp.transit_release_ids.move_id)

    def test_06_report(self):
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14")
        self._receive(order.picking_ids, {self.tela_a: 300})
        wizard = self.env["purchase.import.transit.report.wizard"].create({"date": "2026-12-31", "import_ids": [Command.set(imp.ids)]})
        wizard.action_compute()
        self.assertAlmostEqual(wizard.goods_total, 9600000.0)
        wizard = self.env["purchase.import.transit.report.wizard"].create({"date": "2026-12-31"})
        wizard.action_compute()
        self.assertAlmostEqual(wizard.goods_difference, 0.0)
        content, report_format = self.env["ir.actions.report"]._render(
            "purchase_import.action_report_transit_xlsx", wizard.ids)
        self.assertEqual(report_format, "xlsx")
        self.assertTrue(content)

    def test_07_received_before_invoice(self):
        """La mercancía llega antes que su factura: Db 1435 / Cr 1465 y la factura lo cruza."""
        self.tela_a.purchase_method = "receive"
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        self._receive(order.picking_ids, {self.tela_a: 150})
        received = imp.transit_received_line_ids
        self.assertEqual(received.quantity, 150)
        # Valor de la recepción: precio de la OC a la tasa del día de la recepción.
        value = received.amount
        self.assertTrue(value)
        self.assertAlmostEqual(self._balance(self.a_transit), -value)
        self.assertAlmostEqual(self._balance(self.a_stock), value)

        bill = self._bill(order, "2026-10-22", {self.tela_a: 150})
        self.assertEqual(received.state, "released")
        self.assertTrue(bill.transit_release_ids)
        self.assertFalse(bill.transit_line_ids)
        self.assertAlmostEqual(self._balance(self.a_transit), 0.0)
        # 1435 queda con el valor de la factura (TRM 3.250).
        self.assertAlmostEqual(self._balance(self.a_stock), 150 * 15 * 3250)

        bill.button_draft()
        self.assertEqual(received.state, "transit")
        self.assertAlmostEqual(self._balance(self.a_transit), -value)
        bill.action_post()
        self.assertAlmostEqual(self._balance(self.a_transit), 0.0)

        # Backorder sin factura y devolución parcial al proveedor.
        backorder = self._pending_picking(order)
        self._receive(backorder, {self.tela_a: 350})
        wizard = self.env["stock.return.picking"].with_context(
            active_id=backorder.id, active_model="stock.picking").create({})
        wizard.product_return_moves.quantity = 50
        returned = self.env["stock.picking"].browse(wizard.action_create_returns()["res_id"])
        self._receive(returned, {self.tela_a: 50})
        pending = imp.transit_received_amount_pending
        self.assertEqual(imp.transit_received_line_ids.filtered(lambda l: l.state != "released").mapped("qty_pending"), [300.0])
        self.assertAlmostEqual(self._balance(self.a_transit), -pending)

    def test_08_cost_account_redirect(self):
        """El gasto toma la cuenta de gastos en tránsito del tipo aunque el producto tenga otra."""
        self.freight.property_account_expense_id = self.a_stock
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14")
        self._receive(order.picking_ids, {self.tela_a: 500})
        bill = self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-25")
        self.assertEqual(bill.invoice_line_ids.account_id, self.a_cost)
        self.assertAlmostEqual(imp.transit_cost_amount_released, 1000000.0)
        self.assertAlmostEqual(self._balance(self.a_cost), 0.0)

    def test_09_bill_quantity_from_packing_list(self):
        """La factura toma sola la cantidad de la recepción en «Listo» (packing list)."""
        from odoo.tests import Form
        self.tela_a.purchase_method = "receive"
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        picking = order.picking_ids
        picking.move_ids.quantity = 300
        action = order.action_create_invoice()
        bill = self.env["account.move"].browse(action["res_id"])
        # La factura toma sola la cantidad de la recepción en «Listo» y la deja como packing list.
        self.assertEqual(bill.invoice_line_ids.quantity, 300)
        self.assertEqual(bill.packing_picking_ids, picking)
        # También se puede escoger a mano: la cantidad sigue saliendo de la recepción.
        bill.invoice_line_ids.quantity = 0
        with Form(bill) as form:
            form.invoice_date = fields.Date.to_date("2026-10-22")
            form.packing_picking_ids.remove(picking.id)
            form.packing_picking_ids.add(picking)
        self.assertEqual(bill.invoice_line_ids.quantity, 300)
        bill.action_post()
        self.assertEqual(imp.transit_line_ids.quantity, 300)

    def test_10_tariff_by_product(self):
        """HU-07.1: el arancel se asigna por producto según su % y se libera por lo recibido."""
        Tax = self.env["account.tax"]
        china = self.env.ref("base.cn")
        for product, pct in ((self.tela_a, 10), (self.tela_b, 15)):
            tax = Tax.create({"name": "Arancel %s" % pct, "amount": pct, "amount_type": "percent",
                              "type_tax_use": "purchase"})
            product.product_tmpl_id.tariff_ids = [Command.create({
                "country_id": china.id, "taxes_ids": [Command.set(tax.ids)]})]
        a_tariff = self.env["account.account"].create({
            "code": "T146515", "name": "Arancel en tránsito", "account_type": "asset_current"})
        self.import_type.transit_tariff_account_id = a_tariff
        tariff = self.env["product.product"].create({
            "name": "Arancel", "type": "service", "landed_cost_ok": True, "import_type": "tariff"})
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": self.tela_a.id, "product_qty": 1000, "price_unit": 3.125}),
                Command.create({"product_id": self.tela_b.id, "product_qty": 1000, "price_unit": 2.5}),
                Command.create({"product_id": self.insumo_c.id, "product_qty": 1000, "price_unit": 1.875}),
            ]})
        order.button_confirm()
        imp = self._import(order)
        imp.date_rate = "2026-10-14"
        bill = self._cost_bill(imp, [(tariff, 2244000)], "2026-10-15")
        self.assertEqual(bill.invoice_line_ids.account_id, a_tariff)
        imp.action_moves()
        imp.action_lines()
        by_product = {l.product_id: l.price_tariff_currency for l in imp.line_ids}
        self.assertAlmostEqual(by_product[self.tela_a], 1020000.0, places=0)
        self.assertAlmostEqual(by_product[self.tela_b], 1224000.0, places=0)
        self.assertAlmostEqual(by_product[self.insumo_c], 0.0)
        self.assertAlmostEqual(imp.tariff_difference, 44000.0, places=0)

        self._receive(order.picking_ids, {self.tela_a: 1000, self.tela_b: 1000, self.insumo_c: 1000})
        landed = imp.transit_release_ids.landed_cost_id
        self.assertAlmostEqual(landed.amount_total, 2244000.0)
        # «Por arancel»: cada producto recibe su arancel teórico; Insumo C (0 %) no recibe nada.
        adjustments = {a.product_id: a.additional_landed_cost for a in landed.valuation_adjustment_lines}
        self.assertAlmostEqual(adjustments[self.tela_a], 1020000.0, places=0)
        self.assertAlmostEqual(adjustments[self.insumo_c], 0.0)
        self.assertAlmostEqual(self._balance(a_tariff), 0.0)

    def _service(self, name, cost_type, scope):
        return self.env["product.product"].create({
            "name": name, "type": "service", "landed_cost_ok": True, "import_type": cost_type,
            "import_cost_scope": scope, "property_account_expense_id": self.a_cost.id,
        })

    def _landed_for(self, imp, picking):
        return imp.transit_release_ids.filtered(lambda r: r.picking_id == picking).landed_cost_id

    def _direct_two_products(self, qty_a=600, qty_b=400):
        """600 m de Tela A (USD 15, arancel 10 %) y 400 de Tela B (USD 10, arancel 15 %)."""
        tariff = self._china_tariffs()
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": self.tela_a.id, "product_qty": qty_a, "price_unit": 15}),
                Command.create({"product_id": self.tela_b.id, "product_qty": qty_b, "price_unit": 10}),
            ]})
        order.button_confirm()
        imp = self._import(order)
        imp.date_rate = "2026-10-14"
        self.assertEqual(imp.arrival_mode, "direct")
        self._bill(order, "2026-10-14")
        return order, imp, tariff

    def _adjustments(self, landed):
        res = {}
        for adj in landed.valuation_adjustment_lines:
            res[adj.product_id] = res.get(adj.product_id, 0.0) + adj.additional_landed_cost
        return res

    def test_11_direct_costs_by_receipt(self):
        """Modalidad Directa: cada recepción toma los gastos de lo que recibe, igual que la pestaña Costos."""
        order, imp, tariff = self._direct_two_products()
        self._cost_bill(imp, [(self.freight, 2000000), (self.insurance, 300000), (tariff, 5076000)], "2026-10-15")
        self._receive(order.picking_ids, {self.tela_a: 600})
        first = imp.transit_release_ids.landed_cost_id
        # Flete y seguro por cantidad (60 %) y el arancel propio de Tela A: (28.800.000 + 1.380.000) × 10 %.
        self.assertAlmostEqual(first.amount_total, 1380000 + 3018000)
        self.assertEqual(self._adjustments(first), {self.tela_a: 4398000.0})
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 920000 + 2058000)
        self.assertAlmostEqual(self._balance(self.a_cost), 2978000.0)

        backorder = self._pending_picking(order)
        self._receive(backorder, {self.tela_b: 400})
        self.assertEqual(self._adjustments(self._landed_for(imp, backorder)), {self.tela_b: 2978000.0})
        self.assertAlmostEqual(self.tela_a.standard_price, 48000 + 4398000 / 600)
        self.assertAlmostEqual(self.tela_b.standard_price, 32000 + 2978000 / 400)
        self.assertAlmostEqual(self._balance(self.a_cost), 0.0)
        self.assertEqual((imp.state, imp.transit_state), ("done", "released"))

    def test_11b_direct_late_invoice(self):
        """El gasto facturado tras la primera recepción carga lo recibido y deja el resto pendiente."""
        order, imp, _tariff = self._direct_two_products()
        self._receive(order.picking_ids, {self.tela_a: 600})
        self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-16")
        self.assertEqual(self._adjustments(imp.transit_release_ids.landed_cost_id), {self.tela_a: 600000.0})
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 400000.0)
        self._receive(self._pending_picking(order), {self.tela_b: 400})
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 0.0)
        # Con la importación cerrada, un gasto tardío entra completo.
        self.assertEqual(imp.state, "done")
        self._cost_bill(imp, [(self.insurance, 100000)], "2026-10-17")
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 0.0)
        self.assertAlmostEqual(self._balance(self.a_cost), 0.0)

    def test_11c_direct_close_partial(self):
        """Al cerrar con lo recibido, los gastos que quedaban en tránsito se cargan a lo recibido."""
        self.company.purchase_import_close_partial = True
        order, imp, _tariff = self._direct_two_products()
        self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-15")
        self._receive(order.picking_ids, {self.tela_a: 600})
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 400000.0)
        imp.action_validate()
        self.assertEqual(imp.state, "done")
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 0.0)
        self.assertAlmostEqual(self._balance(self.a_cost), 0.0)
        self.assertAlmostEqual(self.tela_a.standard_price, 48000 + 1000000 / 600)

        # Lo pendiente pasa a otra importación: su gasto no toca lo que recibió la primera.
        other = self._import(order)
        other.action_moves()
        self._cost_bill(other, [(self.freight, 800000)], "2026-10-18")
        self.assertAlmostEqual(other.transit_cost_amount_pending, 800000.0)
        backorder = self._pending_picking(order)
        self._receive(backorder, {self.tela_b: 400})
        self.assertEqual(self._adjustments(self._landed_for(other, backorder)), {self.tela_b: 800000.0})
        self.assertAlmostEqual(self.tela_a.standard_price, 48000 + 1000000 / 600)

    def test_11d_direct_cancelled_backorder(self):
        """Si se cancela lo pendiente, «Hecho» cierra y carga el saldo de los gastos a lo recibido."""
        order, imp, _tariff = self._direct_two_products()
        self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-15")
        self._receive(order.picking_ids, {self.tela_a: 600})
        self._pending_picking(order).action_cancel()
        imp.action_validate()
        self.assertEqual(imp.state, "done")
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 0.0)

    def test_11e_direct_split_methods(self):
        """La porción sigue el método de costo; por peso sin pesos en los productos reparte por cantidad."""
        for cost_type, expected in (("by_weight", 600000.0), ("by_current_cost_price", 692307.69), ("equal", 500000.0)):
            order = self.env["purchase.order"].create({
                "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                    Command.create({"product_id": self.tela_a.id, "product_qty": 600, "price_unit": 15}),
                    Command.create({"product_id": self.tela_b.id, "product_qty": 400, "price_unit": 10}),
                ]})
            order.button_confirm()
            imp = self._import(order, cost_type=cost_type)
            self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-15")
            moves = order.picking_ids.move_ids
            ratio = imp._transit_receipt_ratio(moves.filtered(lambda m: m.product_id == self.tela_a))
            self.assertAlmostEqual(ratio * 1000000, expected, places=2, msg=cost_type)

    def test_11f_direct_two_receipts_at_once(self):
        """Dos órdenes de una importación validadas a la vez: los gastos se reparten entre las dos."""
        self.company.purchase_import_flow = "import"
        order_a, order_b = self._po(self.tela_a, 600, 15), self._po(self.tela_b, 400, 10)
        imp = self._import(order_a | order_b)
        self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-15")
        for move in (order_a | order_b).picking_ids.move_ids:
            move.write({"quantity": move.product_uom_qty, "picked": True})
        imp.action_validate()
        self.assertEqual(imp.state, "done")
        self.assertEqual(self._adjustments(imp.transit_release_ids.landed_cost_id),
                         {self.tela_a: 600000.0, self.tela_b: 400000.0})
        self.assertAlmostEqual(self._balance(self.a_cost), 0.0)

    def test_12_theoretical_vat_ignores_vendor_fiscal_position(self):
        """El IVA de la declaración no depende de la posición fiscal del proveedor del exterior."""
        Tax = self.env["account.tax"]
        vat, exempt, withholding = Tax.create([
            {"name": name, "amount": amount, "amount_type": "percent", "type_tax_use": "purchase"}
            for name, amount in (("IVA 19 T", 19), ("IVA 0 T", 0), ("Retención T", -2.5))
        ])
        position = self.env["account.fiscal.position"].create({"name": "Exterior"})
        exempt.write({"fiscal_position_ids": [Command.link(position.id)], "original_tax_ids": [Command.link(vat.id)]})
        self.vendor.property_account_position_id = position
        self.assertEqual(position.map_tax(vat), exempt)
        self.tela_a.supplier_taxes_id = [Command.set((vat | withholding).ids)]
        order = self._po(self.tela_a, 100, 10)
        imp = self._import(order)
        imp.date_rate = "2026-10-14"
        imp.action_moves()
        imp.action_lines()
        self.assertAlmostEqual(imp.vat_theoretical, 100 * 10 * 3200 * 0.19)
        self._receive(order.picking_ids, {self.tela_a: 100})
        self.assertAlmostEqual(imp.vat_theoretical, 100 * 10 * 3200 * 0.19)

    def test_12b_costs_without_products(self):
        """«Costos» sin productos dice qué falta."""
        imp = self._import(self._po(self.tela_a, 100, 10))
        with self.assertRaisesRegex(UserError, "Debe agregar productos"):
            imp.action_lines()

    def _china_tariffs(self):
        Tax = self.env["account.tax"]
        china = self.env.ref("base.cn")
        for product, pct in ((self.tela_a, 10), (self.tela_b, 15)):
            tax = Tax.create({"name": "Arancel %s %%" % pct, "amount": pct, "amount_type": "percent",
                              "type_tax_use": "purchase"})
            product.product_tmpl_id.tariff_ids = [Command.create({
                "country_id": china.id, "taxes_ids": [Command.set(tax.ids)]})]
        return self.env["product.product"].create({
            "name": "Arancel", "type": "service", "landed_cost_ok": True, "import_type": "tariff"})

    def test_13_import_vat_out_of_cost(self):
        """HU-07.2 escenario 5.5: solo se reparte el arancel; el IVA queda en su cuenta e informativo."""
        tariff = self._china_tariffs()
        vat = self.env["account.tax"].create({"name": "IVA 19", "amount": 19, "amount_type": "percent",
                                              "type_tax_use": "purchase"})
        for product in (self.tela_a, self.tela_b, self.insumo_c):
            product.supplier_taxes_id = [Command.set(vat.ids)]
        a_vat = self.env["account.account"].create({
            "code": "T240801", "name": "IVA descontable", "account_type": "asset_current"})
        vat_product = self.env["product.product"].create({
            "name": "IVA importación", "type": "service", "import_type": "tax",
            "property_account_expense_id": a_vat.id})
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": self.tela_a.id, "product_qty": 1000, "price_unit": 3.125, "tax_ids": []}),
                Command.create({"product_id": self.tela_b.id, "product_qty": 1000, "price_unit": 2.5, "tax_ids": []}),
                Command.create({"product_id": self.insumo_c.id, "product_qty": 1000, "price_unit": 1.875, "tax_ids": []}),
            ]})
        order.button_confirm()
        imp = self._import(order)
        imp.date_rate = "2026-10-14"
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.agent.id, "invoice_date": "2026-10-15",
            "date": "2026-10-15", "currency_id": self.company.currency_id.id,
            "imports_ids": [Command.set(imp.ids)],
            "invoice_line_ids": [
                Command.create({"product_id": tariff.id, "quantity": 1, "price_unit": 2244000,
                                "tax_ids": [], "is_landed_costs_line": True}),
                Command.create({"product_id": vat_product.id, "quantity": 1, "price_unit": 4986360,
                                "tax_ids": []}),
            ]})
        bill.action_post()
        self.assertEqual(imp.transit_cost_line_ids.mapped("cost_type"), ["tariff"])
        imp.action_moves()
        imp.action_lines()
        self.assertTrue(imp.vat_deductible)
        self.assertAlmostEqual(imp.vat_invoiced, 4986360.0)
        self.assertAlmostEqual(imp.vat_difference, 0.0)
        line_a = imp.line_ids.filtered(lambda l: l.product_id == self.tela_a)
        # El IVA no suma al costo: subtotal = solo el arancel.
        self.assertAlmostEqual(line_a.price_subtotal_currency, 1020000.0, places=0)
        self._receive(order.picking_ids, {self.tela_a: 1000, self.tela_b: 1000, self.insumo_c: 1000})
        landed = imp.transit_release_ids.landed_cost_id
        self.assertAlmostEqual(landed.amount_total, 2244000.0)
        self.assertAlmostEqual(self._balance(a_vat), 4986360.0)

    def test_14_tariff_checks_and_cancel(self):
        """«Por arancel» sin base no se valida y un costo en destino cancelado vuelve a pendiente."""
        tariff = self._china_tariffs()
        order = self._po(self.insumo_c, 10, 3)
        self._receive(order.picking_ids, {self.insumo_c: 10})
        landed = self.env["stock.landed.cost"].create({
            "picking_ids": [Command.set(order.picking_ids.ids)],
            "cost_lines": [Command.create({"product_id": tariff.id, "name": "Arancel", "price_unit": 1000,
                                           "split_method": "by_tariff", "account_id": self.a_cost.id})],
            "tariff_missing_confirmed": True,
        })
        with self.assertRaises(UserError):
            landed.button_validate()

        self.import_type.with_context(transit_policy_confirmed=True).transit_policy = "control"
        order = self._po(self.tela_a, 100, 15)
        imp = self._import(order)
        self._cost_bill(imp, [(self.freight, 500000)], "2026-10-15")
        self._receive(order.picking_ids, {self.tela_a: 100})
        generated = imp.transit_release_ids.landed_cost_id
        self.assertEqual(generated.state, "draft")
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 0.0)
        generated.button_cancel()
        self.assertAlmostEqual(imp.transit_cost_amount_pending, 500000.0)

    # ------------------------------------------------------- Zona Franca: traslados

    def _zf_setup(self):
        self.import_type.arrival_mode = "free_zone"
        self.a_tariff = self.env["account.account"].create({
            "code": "T146515", "name": "Arancel en tránsito", "account_type": "asset_current"})
        self.import_type.transit_tariff_account_id = self.a_tariff
        self.tariff = self._service("Arancel", "tariff", "specific")
        self.land_freight = self._service("Flete ZF → bodega", "freight", "specific")
        self.agency = self._service("Agenciamiento", "expense", "specific")
        self.storage = self._service("Bodegaje", "expense", "specific")

    def _specific_bill(self, imp, transfer, lines, date):
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.agent.id, "invoice_date": date, "date": date,
            "currency_id": self.company.currency_id.id, "imports_ids": [Command.set(imp.ids)],
            "import_zf_transfer_id": transfer.id if transfer else False,
            "invoice_line_ids": [Command.create({
                "product_id": product.id, "quantity": 1, "price_unit": amount, "tax_ids": [],
                "is_landed_costs_line": True,
            }) for product, amount in lines],
        })
        bill.action_post()
        return bill

    def _zf_transfer(self, imp, qty=None, declaration="DI-1"):
        action = imp.action_new_zf_transfer()
        transfer = self.env["import.zf.transfer"].browse(action["res_id"])
        for line in transfer.line_ids:
            if qty and line.product_id in qty:
                line.quantity = qty[line.product_id]
        transfer.declaration_number = declaration
        transfer.release_date = "2026-10-20"
        return transfer

    def test_15_zf_pi0003_example(self):
        """Ejemplo PI0003: 500 m en Zona Franca de una OC de 1.000 m, dos traslados (HU-08 a HU-12)."""
        self._zf_setup()
        order = self._po(self.tela_a, 1000, 15)
        imp = self._import(order)
        self.assertEqual(imp.arrival_mode, "free_zone")
        self._bill(order, "2026-10-14", {self.tela_a: 500})
        zf = imp.zf_product_ids
        self.assertEqual((zf.qty_ordered, zf.qty_invoiced, zf.qty_zf), (1000, 500, 500))
        with self.assertRaises(ValidationError):
            zf.qty_zf = 600
        self._cost_bill(imp, [(self.freight, 2200000), (self.insurance, 300000)], "2026-10-16")
        # La recepción no se valida desde Inventario: se ingresa con el traslado.
        with self.assertRaises(UserError):
            self._receive(order.picking_ids, {self.tela_a: 200})

        t1 = self._zf_transfer(imp, {self.tela_a: 200}, "DI-482001")
        self.assertEqual(t1.name, "TRS/%s/001" % imp.name)
        t2 = self._zf_transfer(imp, declaration="DI-482002")
        self.assertEqual(t2.line_ids.quantity, 300)
        self.assertEqual(imp.zf_qty_to_transfer, 0)
        with self.assertRaises(UserError):
            imp.action_new_zf_transfer()
        with self.assertRaises(ValidationError):
            t2.line_ids.quantity = 301

        # Un gasto específico sin traslado no se publica (HU-10).
        with self.assertRaises(UserError):
            self._specific_bill(imp, False, [(self.tariff, 1060000)], "2026-10-20")
        b1 = self._specific_bill(imp, t1, [
            (self.tariff, 1060000), (self.agency, 100000), (self.storage, 60000), (self.land_freight, 180000),
        ], "2026-10-20")
        self.assertEqual(b1.invoice_line_ids.import_zf_transfer_id, t1)
        self.assertEqual(b1.invoice_line_ids.filtered(lambda l: l.product_id == self.tariff).account_id, self.a_tariff)
        self.assertAlmostEqual(t1.specific_amount, 1400000.0)
        self.assertAlmostEqual(t1.common_amount, 1000000.0)  # estimación antes del ingreso
        self.assertAlmostEqual(t1.tariff_invoiced, 1060000.0)
        with self.assertRaises(UserError):
            t1.action_cancel()
        with self.assertRaises(UserError):
            t1.action_ingress()

        t1.action_nationalize()
        t1.action_ingress()
        self.assertEqual(t1.state, "done")
        self.assertEqual(t1.picking_ids.state, "done")
        self.assertEqual(t1.picking_ids.move_ids.quantity, 200)
        self.assertEqual(self._pending_picking(order).move_ids.product_uom_qty, 800)
        self.assertAlmostEqual(t1.initial_value, 9600000.0)
        self.assertAlmostEqual(t1.common_amount, 1000000.0)
        # Asientos separados: uno por la factura común y otro por la del traslado.
        self.assertEqual(sorted(t1.landed_cost_ids.mapped("amount_total")), [1000000.0, 1400000.0])
        self.assertEqual(len(t1.landed_cost_ids.account_move_id), 2)
        self.assertAlmostEqual(t1.unit_cost, 60000.0)
        self.assertAlmostEqual(self.tela_a.standard_price, 60000.0)
        self.assertAlmostEqual(self._balance(self.a_transit), 14400000.0)
        self.assertAlmostEqual(self._balance(self.a_cost), 1500000.0)
        self.assertAlmostEqual(self._balance(self.a_tariff), 0.0)
        self.assertEqual((imp.zf_qty_remaining, imp.zf_value_remaining), (300, 14400000.0))

        self._specific_bill(imp, t2, [
            (self.tariff, 1590000), (self.land_freight, 250000), (self.agency, 100000), (self.storage, 220000),
        ], "2026-11-05")
        t2.action_nationalize()
        t2.action_ingress()
        self.assertEqual(sorted(t2.landed_cost_ids.mapped("amount_total")), [1500000.0, 2160000.0])
        self.assertAlmostEqual(t2.common_amount, 1500000.0)
        self.assertAlmostEqual(t2.unit_cost, 60200.0)
        for account in (self.a_transit, self.a_cost, self.a_tariff):
            self.assertAlmostEqual(self._balance(account), 0.0)
        self.assertEqual(imp.zf_qty_remaining, 0)
        self.assertEqual(imp.transit_state, "released")
        with self.assertRaises(ValidationError):
            imp.arrival_mode = "direct"

    def test_16_zf_late_invoices(self):
        """Facturas antes del ingreso del traslado anterior, después del ingreso y cantidad en ZF corregida."""
        self._zf_setup()
        order = self._po(self.tela_a, 1000, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14", {self.tela_a: 500})
        imp.zf_product_ids.qty_zf = 400
        self.assertTrue(imp.zf_product_ids.qty_zf_manual)
        t1 = self._zf_transfer(imp, {self.tela_a: 200})
        t2 = self._zf_transfer(imp, declaration="DI-2")
        self.assertEqual(t2.line_ids.quantity, 200)
        self._specific_bill(imp, t1, [(self.agency, 100000)], "2026-10-20")
        # La factura del segundo traslado llega antes de ingresar el primero.
        self._specific_bill(imp, t2, [(self.agency, 300000)], "2026-10-20")
        t1.action_nationalize()
        t1.action_ingress()
        self.assertEqual(t1.landed_cost_ids.mapped("amount_total"), [100000.0])
        self.assertAlmostEqual(imp.transit_cost_specific_pending, 300000.0)

        # Común que llega con un traslado en bodega: se aplica la porción de lo ingresado (200 / 400).
        self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-22")
        self.assertAlmostEqual(t1.common_amount, 500000.0)
        # Específica que llega después del ingreso: se aplica de inmediato a su traslado.
        self._specific_bill(imp, t1, [(self.storage, 40000)], "2026-10-23")
        self.assertAlmostEqual(t1.specific_released, 140000.0)
        self.assertAlmostEqual(t1.unit_cost, (9600000 + 500000 + 140000) / 200)

        t2.action_nationalize()
        t2.action_ingress()
        self.assertAlmostEqual(t2.common_amount, 500000.0)
        self.assertAlmostEqual(self._balance(self.a_cost), 0.0)
        # Lo facturado que no llegó a Zona Franca (100 m) sigue en tránsito.
        self.assertAlmostEqual(self._balance(self.a_transit), 100 * 48000)

    def test_17_zf_lots(self):
        """HU-13: 10 rollos de 50 m para un traslado de 500 m; la OC y la importación no cambian."""
        self._zf_setup()
        categ = self.tela_a.categ_id
        tela_lot = self.env["product.product"].create({
            "name": "Tela con lote", "default_code": "41000-63", "is_storable": True, "categ_id": categ.id,
            "uom_id": self.uom_m.id, "tracking": "lot"})
        order = self._po(tela_lot, 2000, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14", {tela_lot: 1000})
        transfer = self._zf_transfer(imp, {tela_lot: 500}, "DI-482105")
        transfer.action_nationalize()
        with self.assertRaises(UserError):
            transfer.action_ingress()  # sin rollos
        rows = ["Traslado\tOrden de compra\tReferencia\tProducto\tLote / Rollo\tCantidad\tComentario\tDIM"]
        rows += ["%s\t%s\t41000-63\t\tR-2210-%02d\t50\t\t" % (transfer.name, order.name, n) for n in range(1, 11)]
        Wizard = self.env["import.zf.transfer.lot.import"]
        wizard = Wizard.create({"transfer_id": transfer.id, "lot_text": "\n".join(rows + [rows[1]])})
        wizard.action_preview()
        self.assertEqual((wizard.valid_count, wizard.error_count), (10, 1))  # lote repetido
        self.assertEqual(wizard.summary_ids.status, "ok")
        over = Wizard.create({"transfer_id": transfer.id, "lot_text": "\n".join(
            rows + ["%s\t%s\t41000-63\t\tR-X\t5" % (transfer.name, order.name)])})
        over.action_preview()
        self.assertEqual(over.more_count, 1)
        with self.assertRaises(UserError):
            over.action_import()
        wizard.action_import()
        self.assertEqual(transfer.roll_count, 10)
        self.assertEqual(transfer.lot_ids[:1].dim, "DI-482105")

        transfer.action_ingress()
        picking = transfer.picking_ids
        self.assertEqual(picking.move_ids.quantity, 500)
        self.assertEqual(len(picking.move_ids.move_line_ids.lot_id), 10)
        self.assertTrue(all(transfer.lot_ids.mapped("loaded")))
        self.assertEqual(self._pending_picking(order).move_ids.product_uom_qty, 1500)
        self.assertEqual(order.order_line.product_qty, 2000)
        self.assertEqual(imp.zf_product_ids.qty_remaining, 500)
        self.assertAlmostEqual(transfer.initial_value, 500 * 48000)

    def _lot_product(self, code="41000-63"):
        return self.env["product.product"].create({
            "name": "Tela con lote", "default_code": code, "is_storable": True, "categ_id": self.tela_a.categ_id.id,
            "uom_id": self.uom_m.id, "tracking": "lot"})

    def _receipt_lots(self, order, product, lots):
        """Lotes cargados en la recepción pendiente antes del traslado (como desde Inventario)."""
        moves = order.order_line.filtered(lambda l: l.product_id == product).move_ids.filtered(
            lambda m: m.state not in ("done", "cancel"))
        self.env["import.zf.transfer"]._apply_lot_rows(moves, [{"lot_name": n, "quantity": q} for n, q in lots])

    def _load_lots(self, transfer, order, code, lots, adjust=True):
        rows = ["%s\t%s\t%s\t\t%s\t%s" % (transfer.name, order.name, code, name, qty) for name, qty in lots]
        self.env["import.zf.transfer.lot.import"].create({
            "transfer_id": transfer.id, "lot_text": "\n".join(rows), "adjust_quantity": adjust}).action_import()

    def test_18_zf_partial_lots_backorder(self):
        """Lotes por menos que el traslado: como un parcial, entra lo cargado y el resto sigue en Zona Franca."""
        self._zf_setup()
        tela = self._lot_product()
        order = self._po(tela, 2000, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14", {tela: 1000})
        self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-16")
        transfer = self._zf_transfer(imp)
        self.assertEqual(transfer.line_ids.quantity, 1000)
        self._load_lots(transfer, order, "41000-63", [("RRT5", 10)], adjust=False)
        transfer.action_nationalize()
        action = transfer.action_ingress()
        self.assertEqual(transfer.state, "nationalized")
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual((wizard.line_ids.qty_transfer, wizard.line_ids.qty_lots), (1000, 10))
        wizard.action_confirm()
        self.assertEqual(transfer.state, "done")
        self.assertEqual(transfer.line_ids.quantity, 10)
        self.assertEqual(transfer.picking_ids.move_ids.quantity, 10)
        self.assertEqual(transfer.picking_ids.move_ids.move_line_ids.lot_id.name, "RRT5")
        pending = self._pending_picking(order).move_ids
        self.assertEqual(pending.product_uom_qty, 1990)
        # En el backorder la cantidad queda vacía si el producto no tiene lotes asignados.
        self.assertEqual(pending.quantity, 0)
        self.assertEqual(imp.zf_product_ids.qty_remaining, 990)
        self.assertAlmostEqual(transfer.initial_value, 10 * 48000)
        # Los comunes solo sobre lo que entró a bodega: 1.000.000 × 10 / 1.000.
        self.assertAlmostEqual(transfer.common_amount, 10000.0)
        # El siguiente traslado propone lo que sigue en Zona Franca.
        second = self._zf_transfer(imp, declaration="DI-2")
        self.assertEqual(second.line_ids.quantity, 990)

    def test_19_zf_lots_loaded_from_import(self):
        """El botón de la importación sirve en Zona Franca; lo que no entra sigue en el backorder."""
        self._zf_setup()
        tela = self._lot_product()
        order = self._po(tela, 400, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14", {tela: 400})
        imp.action_moves()
        self._receipt_lots(order, tela, [("A%d" % n, 100) for n in range(1, 5)])

        first = self._zf_transfer(imp, {tela: 200})
        # La plantilla trae los lotes de la importación; se dejan los que van en este traslado.
        self.assertEqual([r["lot_name"] for r in first._available_receipt_rows(first.line_ids)], ["A1", "A2", "A3", "A4"])
        self._load_lots(first, order, "41000-63", [("A1", 100), ("A2", 100)])
        first.action_nationalize()
        first.action_ingress()
        self.assertEqual(first.state, "done")
        self.assertEqual(sorted(first.picking_ids.move_ids.move_line_ids.lot_id.mapped("name")), ["A1", "A2"])
        pending = self._pending_picking(order).move_ids
        self.assertEqual(sorted(pending.move_line_ids.mapped(lambda l: l.lot_name or l.lot_id.name)), ["A3", "A4"])

        # Sin cargar nada en el traslado: si los lotes de la importación cuadran, los toma.
        second = self._zf_transfer(imp, declaration="DI-2")
        self.assertEqual(second.line_ids.quantity, 200)
        second.action_nationalize()
        second.action_ingress()
        self.assertEqual(second.state, "done")
        self.assertEqual(sorted(second.lot_ids.mapped("lot_name")), ["A3", "A4"])
        self.assertAlmostEqual(self._balance(self.a_transit), 0.0)

    def test_20_zf_costs_by_product(self):
        """Pestaña Costos del traslado: cada producto con sus gastos; estimado antes y real al ingresar."""
        self._zf_setup()
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": self.tela_a.id, "product_qty": 500, "price_unit": 15}),
                Command.create({"product_id": self.tela_b.id, "product_qty": 500, "price_unit": 10}),
            ]})
        order.button_confirm()
        imp = self._import(order)
        self._bill(order, "2026-10-14")
        self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-16")
        transfer = self._zf_transfer(imp, {self.tela_a: 200, self.tela_b: 300})
        self._specific_bill(imp, transfer, [(self.agency, 500000)], "2026-10-20")
        transfer.action_nationalize()
        self.assertFalse(transfer.single_product)
        self.assertFalse(transfer.unit_cost)

        def check():
            line_a = transfer.line_ids.filtered(lambda l: l.product_id == self.tela_a)
            line_b = transfer.line_ids.filtered(lambda l: l.product_id == self.tela_b)
            # Flete común: 1.000.000 × 500 / 1.000 = 500.000, por cantidad entre los productos.
            self.assertAlmostEqual(line_a.price_freight_currency, 200000.0)
            self.assertAlmostEqual(line_b.price_freight_currency, 300000.0)
            self.assertAlmostEqual(line_a.price_expense_currency, 200000.0)
            self.assertAlmostEqual(line_b.price_expense_currency, 300000.0)
            self.assertAlmostEqual(line_a.price_cost_currency, 200 * 48000)
            self.assertAlmostEqual(line_b.price_cost_currency, 300 * 32000)
            self.assertAlmostEqual(line_a.price_total_unit_currency, 48000 + 400000 / 200)
            self.assertAlmostEqual(line_b.price_total_unit_currency, 32000 + 600000 / 300)
            self.assertEqual((line_a.price_unit, line_a.price_cost), (15, 3000))

        check()
        transfer.action_ingress()
        self.assertEqual(transfer.state, "done")
        transfer.invalidate_recordset()
        transfer.line_ids.invalidate_recordset()
        check()
        self.assertAlmostEqual(self.tela_a.standard_price, 50000.0)
        self.assertAlmostEqual(self.tela_b.standard_price, 34000.0)

    def test_21_bill_quantity_from_import_lots(self):
        """Los lotes cargados desde la importación dan la cantidad de la factura, sin validar la recepción."""
        tela_30, tela_51 = self._lot_product("10021-30"), self._lot_product("10021-51")
        (tela_30 | tela_51).purchase_method = "receive"
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": tela_30.id, "product_qty": 100, "price_unit": 15}),
                Command.create({"product_id": tela_51.id, "product_qty": 150, "price_unit": 15}),
            ]})
        order.button_confirm()
        imp = self._import(order)
        imp.action_moves()
        self._receipt_lots(order, tela_30, [("A1", 50)])
        self._receipt_lots(order, tela_51, [("A2", 150)])
        action = order.action_create_invoice()
        bill = self.env["account.move"].browse(action["res_id"])
        quantities = {line.product_id: line.quantity for line in bill.invoice_line_ids}
        self.assertEqual(quantities, {tela_30: 50, tela_51: 150})
        self.assertEqual(bill.packing_picking_ids, order.picking_ids)
        self.assertEqual(order.picking_ids.state, "assigned")
        self.assertEqual(order.order_line.mapped("qty_received"), [0.0, 0.0])

    def test_22_zf_separate_costs(self):
        """La pestaña Costos no suma los gastos de los traslados y cada factura lleva su asiento."""
        self._zf_setup()
        tela = self._lot_product()
        order = self._po(tela, 150, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14", {tela: 150})
        self._cost_bill(imp, [(self.freight, 1500000)], "2026-10-16")
        imp.action_moves()
        imp.action_lines()
        self.assertAlmostEqual(sum(imp.line_ids.mapped("price_freight_currency")), 1500000.0)

        transfer = self._zf_transfer(imp, declaration=False)
        transfer.release_date = False
        self._load_lots(transfer, order, "41000-63", [("L1", 50)])
        # Lo cargado ajusta el traslado (casilla marcada por defecto).
        self.assertEqual(transfer.line_ids.quantity, 50)
        self._specific_bill(imp, transfer, [(self.land_freight, 500000)], "2026-10-20")
        self._specific_bill(imp, transfer, [(self.agency, 350000)], "2026-10-20")
        imp.action_lines()
        self.assertAlmostEqual(imp.expense_freight_currency, 1500000.0)
        self.assertAlmostEqual(sum(imp.line_ids.mapped("price_freight_currency")), 1500000.0)
        self.assertFalse(sum(imp.line_ids.mapped("price_expense_currency")))

        # Sin declaración ni levante también se nacionaliza e ingresa.
        transfer.action_nationalize()
        transfer.action_ingress()
        self.assertEqual(transfer.state, "done")
        self.assertEqual(sorted(transfer.landed_cost_ids.mapped("amount_total")), [350000.0, 500000.0, 500000.0])
        self.assertEqual(len(transfer.landed_cost_ids.account_move_id), 3)
        self.assertAlmostEqual(transfer.unit_cost, 48000 + 1350000 / 50)
        self.assertAlmostEqual(sum(imp.line_ids.mapped("price_freight_currency")), 1500000.0)
        self.assertEqual(self._pending_picking(order).move_ids.quantity, 0)

    def test_23_zf_backorder_keeps_only_lots(self):
        """El producto que no entra en el traslado queda sin cantidad en el backorder; el que tiene lotes los conserva."""
        self._zf_setup()
        tela_a, tela_b = self._lot_product("L-A"), self._lot_product("L-B")
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": tela_a.id, "product_qty": 100, "price_unit": 30}),
                Command.create({"product_id": tela_b.id, "product_qty": 150, "price_unit": 15}),
            ]})
        order.button_confirm()
        imp = self._import(order)
        self._bill(order, "2026-10-14", {tela_a: 50, tela_b: 100})
        imp.action_moves()
        self._receipt_lots(order, tela_a, [("Q1", 50)])
        self._receipt_lots(order, tela_b, [("Q2", 100)])

        first = self._zf_transfer(imp)
        self._load_lots(first, order, "L-A", [("Q1", 50)])
        first.action_nationalize()
        first.action_ingress()
        self.assertEqual(first.line_ids.product_id, tela_a)
        pending = self._pending_picking(order).move_ids
        by_product = {m.product_id: m for m in pending}
        self.assertEqual(by_product[tela_a].quantity, 0)
        self.assertEqual(by_product[tela_b].quantity, 100)
        self.assertEqual(by_product[tela_b].move_line_ids.mapped(lambda l: l.lot_name or l.lot_id.name), ["Q2"])

        second = self._zf_transfer(imp, declaration="DI-2")
        self.assertEqual(second.line_ids.product_id, tela_b)
        second.action_nationalize()
        second.action_ingress()
        self.assertEqual(second.state, "done")
        # Lo que falta de la orden queda sin cantidad, también el producto que pasó completo al backorder.
        pending = self._pending_picking(order).move_ids
        self.assertEqual(pending.product_id, tela_a | tela_b)
        self.assertEqual(pending.mapped("quantity"), [0.0, 0.0])
        self.assertEqual(sorted(imp.line_ids.mapped("product_qty")), [50.0, 100.0])

    def test_24_zf_no_tariff_in_import_costs(self):
        """En Zona Franca la pestaña Costos de la importación no suma el arancel teórico."""
        self._zf_setup()
        self._china_tariffs()
        order = self._po(self.tela_a, 300, 15)
        imp = self._import(order)
        imp.date_rate = "2026-10-14"
        self._bill(order, "2026-10-14")
        self._cost_bill(imp, [(self.freight, 300000)], "2026-10-16")
        imp.action_moves()
        imp.action_lines()
        line = imp.line_ids
        self.assertTrue(line.price_tariff_theoretical)
        self.assertFalse(line.price_tariff)
        self.assertAlmostEqual(line.price_tariff_currency, 0.0)
        # El total unitario es el mismo del traslado: costo + gastos comunes.
        self.assertAlmostEqual(line.price_total_unit_currency, 48000 + 300000 / 300, places=0)
        transfer = self._zf_transfer(imp)
        self.assertAlmostEqual(transfer.line_ids.price_total_unit_currency, line.price_total_unit_currency, places=0)
        # En Directa el arancel teórico sigue en la pestaña.
        self.import_type.arrival_mode = "direct"
        direct = self._import(self._po(self.tela_a, 100, 15))
        direct.action_moves()
        direct.action_lines()
        # Sin factura de arancel el arancel real queda en blanco; el teórico sigue, también en pesos.
        self.assertFalse(direct.line_ids.price_tariff)
        self.assertTrue(direct.line_ids.price_tariff_theoretical)
        self.assertAlmostEqual(direct.line_ids.price_tariff_theoretical_currency,
                               direct.line_ids.action_currency_convert(direct.line_ids.price_tariff_theoretical))

    def test_25_zf_lot_used_not_in_backorder(self):
        """Un lote de la importación que entra en el traslado no queda en el backorder (PI0041)."""
        self._zf_setup()
        tela = self._lot_product("10021-77")
        order = self._po(tela, 500, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14", {tela: 500})
        imp.action_moves()
        self._receipt_lots(order, tela, [("74551", 500)])
        transfer = self._zf_transfer(imp, {tela: 200})
        self._load_lots(transfer, order, "10021-77", [("74551", 200)])
        transfer.action_nationalize()
        transfer.action_ingress()
        self.assertEqual(transfer.picking_ids.move_ids.quantity, 200)
        pending = self._pending_picking(order).move_ids
        self.assertEqual(pending.product_uom_qty, 300)
        self.assertEqual(pending.quantity, 0)
        self.assertFalse(pending.move_line_ids)

    def test_26_shared_cost_invoice_by_units(self):
        """Una factura de flete en dos importaciones se reparte por unidades (PI0045 / PI0046)."""
        order_a = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": self.tela_a.id, "product_qty": 350, "price_unit": 30}),
                Command.create({"product_id": self.tela_b.id, "product_qty": 350, "price_unit": 450}),
            ]})
        order_b = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": self.tela_a.id, "product_qty": 200, "price_unit": 10}),
                Command.create({"product_id": self.insumo_c.id, "product_qty": 350, "price_unit": 15}),
            ]})
        (order_a | order_b).button_confirm()
        imp_a, imp_b = self._import(order_a), self._import(order_b)
        for imp in imp_a | imp_b:
            imp.action_moves()
            imp.action_lines()
        self._bill(order_a, "2026-10-14")
        self._bill(order_b, "2026-10-14")
        self._receive(order_b.picking_ids, {self.tela_a: 200, self.insumo_c: 350})
        self._cost_bill(imp_a | imp_b, [(self.freight, 2000000)], "2026-10-16")
        lines = (imp_a | imp_b).transit_cost_line_ids
        self.assertEqual({l.import_id: l.amount for l in lines}, {imp_a: 1120000.0, imp_b: 880000.0})
        # La que ya recibió libera su parte; la otra la deja pendiente.
        self.assertAlmostEqual(imp_b.transit_release_ids.landed_cost_id.amount_total, 880000.0)
        self.assertAlmostEqual(imp_a.transit_cost_amount_pending, 1120000.0)
        # La pestaña Costos de cada importación toma la misma porción.
        self.assertAlmostEqual(imp_a.expense_freight_currency, 1120000.0)
        self.assertAlmostEqual(imp_b.expense_freight_currency, 880000.0)

    def test_27_import_on_entries_and_void(self):
        """La importación va en los asientos y anular la factura cancela el asiento de tránsito sin reversión."""
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        bill = self._bill(order, "2026-10-14")
        transit_move = bill.transit_line_ids.move_id
        self.assertEqual(transit_move.import_names, imp.name)
        self.assertEqual(set(transit_move.line_ids.mapped("import_names")), {imp.name})
        self.assertEqual(bill.import_names, imp.name)
        self._cost_bill(imp, [(self.freight, 1000000)], "2026-10-15")
        self._receive(order.picking_ids, {self.tela_a: 500})
        landed = imp.transit_release_ids.landed_cost_id
        self.assertEqual(landed.account_move_id.import_names, imp.name)

        order2 = self._po(self.tela_a, 100, 15)
        imp2 = self._import(order2)
        bill2 = self._bill(order2, "2026-10-14")
        entry = bill2.transit_line_ids.move_id
        entries_before = self.env["account.move"].search_count([("journal_id", "=", self.journal.id)])
        bill2.button_draft()
        self.assertEqual(entry.state, "cancel")
        self.assertEqual(self.env["account.move"].search_count([("journal_id", "=", self.journal.id)]), entries_before)
        self.assertEqual(bill2.transit_line_ids.state, "cancel")
        bill2.action_post()
        self.assertEqual(bill2.transit_line_ids.filtered(lambda l: l.state != "cancel").move_id.state, "posted")
        self.assertAlmostEqual(imp2.transit_amount_pending, 100 * 48000)

    def test_28_auxiliary_report_import_column(self):
        """El Libro Auxiliar muestra la importación de cada apunte."""
        if "account.auxiliary.wizard" not in self.env or "city_id" not in self.env["account.move.line"]._fields:
            self.skipTest("Sin el Libro Auxiliar completo (account_report y account_tax)")
        wizard = self.env["account.auxiliary.wizard"].create({
            "date_from": "2026-10-01", "date_to": "2026-10-31", "accounts_ids": [Command.set(self.a_transit.ids)],
        })
        # Sin las funciones avanzadas el informe no trae la columna.
        self.company.purchase_import_advanced = False
        self.assertNotIn("import_name", [key for key, _label in wizard.prepare_header()])
        self.company.purchase_import_advanced = True
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14")
        self.env.flush_all()  # el informe lee con SQL
        header = [key for key, _label in wizard.prepare_header()]
        self.assertEqual(header[header.index("line") + 1], "import_name")
        rows = wizard.prepare_data()["report_data"]
        self.assertIn(imp.name, [row.get("import_name") for row in rows])
        self.assertTrue(all(list(row)[list(row).index("line") + 1] == "import_name" for row in rows))

    # ------------------------------------------------------------------ lotes desde la importación

    def _import_lots(self, imp, rows, keep=False):
        wizard = self.env["purchase.import.lot.import"].create({
            "import_id": imp.id, "keep_lines": keep, "lot_text": "\n".join("\t".join(r) for r in rows)})
        wizard.action_preview()
        return wizard

    def test_29_import_lots_from_import(self):
        """Cargue masivo de lotes y seriales de todas las órdenes desde el botón de la importación."""
        tela = self._lot_product("10021-30")
        serial = self.env["product.product"].create({
            "name": "Máquina", "default_code": "MAQ-1", "is_storable": True,
            "categ_id": self.tela_a.categ_id.id, "tracking": "serial"})
        order_1 = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": tela.id, "product_qty": 100, "price_unit": 15}),
                Command.create({"product_id": serial.id, "product_qty": 2, "price_unit": 900}),
            ]})
        order_2 = self._po(tela, 60, 15)
        order_1.button_confirm()
        imp = self._import(order_1 | order_2)
        imp.action_moves()
        action = imp.action_open_lot_import()
        self.assertEqual(action["res_model"], "purchase.import.lot.import")
        template = self.env["purchase.import.lot.import"].browse(action["res_id"])
        self.assertEqual(template.action_download_template()["type"], "ir.actions.act_url")
        self.assertTrue(template.template_file)

        header = ["Orden de compra", "Referencia", "Producto", "Lote / Serie", "Cantidad", "Comentario", "DIM"]
        rows = [
            header,
            [order_1.name, "10021-30", "", "L1", "60", "Rollo con defecto", "DI-77"],
            [order_1.name, "10021-30", "", "L2", "40", "", ""],
            [order_2.name, "10021-30", "", "L3", "70", "", ""],          # supera lo pendiente: advertencia
            ["", "10021-30", "", "L4", "10", "", ""],                      # producto en dos órdenes
            ["", "MAQ-1", "", "S1", "", "", ""],                           # una sola orden; serial = 1
            ["", "MAQ-1", "", "S2", "2", "", ""],                          # serial con cantidad 2
            ["", "MAQ-1", "", "S1", "1", "", ""],                          # repetido
            ["", "NO-EXISTE", "", "X", "1", "", ""],
        ]
        wizard = self._import_lots(imp, rows)
        self.assertEqual((wizard.valid_count, wizard.error_count, wizard.warning_count), (4, 4, 1))
        reasons = wizard.line_ids.filtered(lambda l: l.status == "error").mapped("reason")
        self.assertTrue(any("varias órdenes" in r for r in reasons))
        wizard.action_import()

        def lots(order, product):
            moves = order.order_line.filtered(lambda l: l.product_id == product).move_ids
            return sorted((l.lot_id.name, l.quantity) for l in moves.move_line_ids)

        self.assertEqual(lots(order_1, tela), [("L1", 60), ("L2", 40)])
        self.assertEqual(lots(order_2, tela), [("L3", 70)])
        self.assertEqual(lots(order_1, serial), [("S1", 1)])
        lot_l1 = self.env["stock.lot"].search([("name", "=", "L1"), ("product_id", "=", tela.id)])
        self.assertIn("Rollo con defecto", lot_l1.note)
        self.assertEqual(order_1.order_line.filtered(lambda l: l.product_id == tela).move_ids.x_dim_number, "DI-77")

        # Conservar líneas: se agrega el segundo serial y no se repite un lote ya cargado.
        more = self._import_lots(imp, [["", "MAQ-1", "", "S2", "1"], ["", "MAQ-1", "", "S1", "1"]], keep=True)
        self.assertEqual((more.valid_count, more.error_count), (1, 1))
        more.action_import()
        self.assertEqual(lots(order_1, serial), [("S1", 1), ("S2", 1)])
        # Reemplazar: solo cambian los productos del archivo.
        self._import_lots(imp, [[order_2.name, "10021-30", "", "L5", "60"]]).action_import()
        self.assertEqual(lots(order_2, tela), [("L5", 60)])
        self.assertEqual(lots(order_1, tela), [("L1", 60), ("L2", 40)])

        # La recepción queda lista con los lotes y la importación los valida.
        picking = order_1.picking_ids
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        self.assertEqual(sorted(picking.move_line_ids.lot_id.mapped("name")), ["L1", "L2", "S1", "S2"])
        # Un lote con existencias no se vuelve a usar.
        again = self._import_lots(imp, [[order_2.name, "10021-30", "", "L1", "10"]])
        self.assertEqual(again.error_count, 1)

    def test_30_zf_takes_lots_from_import_wizard(self):
        """En Zona Franca el traslado toma los lotes cargados con el botón de la importación."""
        self._zf_setup()
        tela = self._lot_product()
        order = self._po(tela, 400, 15)
        imp = self._import(order)
        self._bill(order, "2026-10-14", {tela: 400})
        imp.action_moves()
        rows = [["", "41000-63", "", "A%d" % n, "100"] for n in range(1, 5)]
        self._import_lots(imp, rows).action_import()
        transfer = self._zf_transfer(imp, {tela: 200})
        self.assertEqual([r["lot_name"] for r in transfer._available_receipt_rows(transfer.line_ids)],
                         ["A1", "A2", "A3", "A4"])
        self._load_lots(transfer, order, "41000-63", [("A1", 100), ("A2", 100)])
        transfer.action_nationalize()
        transfer.action_ingress()
        self.assertEqual(sorted(transfer.picking_ids.move_ids.move_line_ids.lot_id.mapped("name")), ["A1", "A2"])

    def test_31_import_lots_requires_products(self):
        """Sin productos con lote pendientes, el botón avisa en vez de abrir un asistente vacío."""
        order = self._po(self.tela_a, 10, 15)
        imp = self._import(order)
        imp.action_moves()
        with self.assertRaises(UserError):
            imp.action_open_lot_import()

    # ------------------------------------------------------- política «Funciones avanzadas»

    def test_32_policy_off_no_transit(self):
        """Sin las funciones avanzadas no hay tránsito ni flujo por recepción, aunque la compañía
        tenga ese flujo elegido y la importación un tipo con control de tránsito."""
        order = self._po(self.tela_a, 500, 15)
        imp = self._import(order)
        self.company.purchase_import_advanced = False
        bill = self._bill(order, "2026-10-14")
        self._cost_bill(imp, [(self.freight, 3200000)], "2026-10-15")
        self.assertFalse(bill.transit_line_ids)
        self.assertFalse(imp.transit_cost_line_ids)
        self.assertEqual(imp.transit_state, "none")
        self.assertAlmostEqual(self._balance(self.a_transit), 0.0)
        # La recepción solo se valida desde la importación, como antes.
        picking = order.picking_ids
        picking.move_ids.write({"quantity": 500, "picked": True})
        with self.assertRaises(UserError):
            picking.with_context(skip_backorder=True).button_validate()
        imp.action_validate()
        self.assertEqual((imp.state, picking.state), ("done", "done"))
        self.assertFalse(imp.transit_received_line_ids)
        self.assertFalse(imp.transit_release_ids)

    def test_33_policy_off_previous_costs(self):
        """Sin las funciones avanzadas el arancel se reparte con el método de costo y el IVA de
        importación suma al costo (el mismo caso de test_13 con la política apagada)."""
        tariff = self._china_tariffs()
        vat = self.env["account.tax"].create({"name": "IVA 19", "amount": 19, "amount_type": "percent",
                                              "type_tax_use": "purchase"})
        for product in (self.tela_a, self.tela_b, self.insumo_c):
            product.supplier_taxes_id = [Command.set(vat.ids)]
        vat_product = self.env["product.product"].create({
            "name": "IVA importación", "type": "service", "landed_cost_ok": True, "import_type": "tax"})
        order = self.env["purchase.order"].create({
            "partner_id": self.vendor.id, "currency_id": self.foreign.id, "order_line": [
                Command.create({"product_id": self.tela_a.id, "product_qty": 1000, "price_unit": 3.125, "tax_ids": []}),
                Command.create({"product_id": self.tela_b.id, "product_qty": 1000, "price_unit": 2.5, "tax_ids": []}),
                Command.create({"product_id": self.insumo_c.id, "product_qty": 1000, "price_unit": 1.875, "tax_ids": []}),
            ]})
        order.button_confirm()
        imp = self._import(order)
        imp.date_rate = "2026-10-14"
        self.company.purchase_import_advanced = False
        bill = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": self.agent.id, "invoice_date": "2026-10-15",
            "date": "2026-10-15", "currency_id": self.company.currency_id.id,
            "imports_ids": [Command.set(imp.ids)],
            "invoice_line_ids": [
                Command.create({"product_id": tariff.id, "quantity": 1, "price_unit": 2244000,
                                "tax_ids": [], "is_landed_costs_line": True}),
                Command.create({"product_id": vat_product.id, "quantity": 1, "price_unit": 4986360,
                                "tax_ids": [], "is_landed_costs_line": True}),
            ]})
        bill.action_post()
        self.assertFalse(imp.transit_cost_line_ids)
        imp.action_moves()
        imp.action_lines()
        self.assertFalse(imp.vat_deductible)
        self.assertFalse(imp.vat_theoretical or imp.tariff_theoretical)
        # Arancel e IVA por cantidad (1/3 a cada producto, también al que no tiene arancel) y
        # ambos dentro del costo.
        for line in imp.line_ids:
            self.assertAlmostEqual(line.price_tariff_currency, 748000.0, places=0)
            self.assertAlmostEqual(line.price_import_tax_currency, 1662120.0, places=0)
            self.assertAlmostEqual(line.price_subtotal_currency, 2410120.0, places=0)
        # El costo en destino manual conserva el IVA y no propone «Por arancel».
        landed = self.env["stock.landed.cost"].browse(bill.button_create_landed_costs()["res_id"])
        self.assertNotIn("by_tariff", landed.cost_lines.mapped("split_method"))
        landed._exclude_vat_lines()
        self.assertEqual(len(landed.cost_lines), 2)

    def test_34_policy_off_shared_invoice_by_cost(self):
        """Sin las funciones avanzadas una factura en dos importaciones se reparte por su costo."""
        order_a, order_b = self._po(self.tela_a, 300, 10), self._po(self.tela_b, 100, 10)
        imp_a, imp_b = self._import(order_a), self._import(order_b)
        (imp_a | imp_b).type_id = self.env["purchase.import.type"].create({"name": "Sin tránsito"})
        for imp in imp_a | imp_b:
            imp.action_moves()
            imp.action_lines()
        bill = self._cost_bill(imp_a | imp_b, [(self.freight, 2000000)], "2026-10-16")
        self.assertAlmostEqual(imp_a._import_cost_share(bill), 0.75)
        self.company.purchase_import_advanced = False
        (imp_a | imp_b).invalidate_recordset()
        self.assertAlmostEqual(imp_a._import_cost_share(bill), imp_a.price_cost / (imp_a.price_cost + imp_b.price_cost))
        self.assertEqual(imp_a._import_cost_line_share(bill), 1.0)

    def test_35_policy_menus_guard_and_first_activation(self):
        """La política maneja los menús, no se apaga con mercancía en tránsito y, al llegar a una
        base que ya usaba las funciones avanzadas, queda activa en esas compañías."""
        Company = self.env["res.company"]
        menu = self.env.ref("purchase_import.menu_purchase_import_type")
        view = self.env.ref("purchase_import.view_purchase_import_tree_transit")
        self.assertTrue(menu.active and view.active)

        order = self._po(self.tela_a, 500, 15)
        self._import(order)
        bill = self._bill(order, "2026-10-14")
        with self.assertRaises(UserError):
            self.company.purchase_import_advanced = False
        bill.button_draft()
        self.company.purchase_import_advanced = False
        if not Company.search_count([("purchase_import_advanced", "=", True)]):
            self.assertFalse(menu.active or view.active)

        other = Company.create({"name": "Compañía sin importaciones"})
        self.assertFalse(other.purchase_import_advanced)
        self.env.flush_all()
        Company._purchase_import_advanced_init()
        Company._purchase_import_sync_advanced_ui()
        # Esta compañía ya tenía tipos de importación y el flujo por recepción; la otra, nada.
        self.assertTrue(self.company.purchase_import_advanced)
        self.assertFalse(other.purchase_import_advanced)
        self.assertTrue(menu.active and view.active)
