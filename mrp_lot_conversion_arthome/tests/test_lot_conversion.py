# -*- coding: utf-8 -*-

from odoo import Command
from odoo.addons.base.tests.common import BaseCommon
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestLotConversion(BaseCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        # Bodega propia de la prueba, para no depender de cómo esté configurada la base (pasos de fabricación).
        cls.warehouse = cls.env['stock.warehouse'].create({
            'name': 'Bodega conversión de lotes', 'code': 'WLC', 'company_id': cls.company.id})
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.categ = cls.env['product.category'].create({
            'name': 'Textiles (lot conversion test)',
            'property_cost_method': 'average',
        })
        cls.product_a = cls._create_product('Adara Gris A', 10.0)
        cls.product_b = cls._create_product('Adara Negro B', 0.0)
        cls.bom = cls._create_bom(cls.product_b, cls.product_a, 1.0, 1.0)

    @classmethod
    def _create_product(cls, name, price, company=None):
        return cls.env['product.product'].create({
            'name': name,
            'is_storable': True,
            'tracking': 'lot',
            'categ_id': cls.categ.id,
            'standard_price': price,
            'company_id': company.id if company else False,
        })

    @classmethod
    def _create_bom(cls, finished, component, finished_qty, component_qty, **vals):
        return cls.env['mrp.bom'].create(dict({
            'product_tmpl_id': finished.product_tmpl_id.id,
            'product_qty': finished_qty,
            'is_lot_conversion': True,
            'bom_line_ids': [Command.create({'product_id': component.id, 'product_qty': component_qty})],
        }, **vals))

    def _stock(self, product, lot_name, qty, location=None):
        lot = self.env['stock.lot'].search([('product_id', '=', product.id), ('name', '=', lot_name)])
        lot = lot or self.env['stock.lot'].create({
            'name': lot_name, 'product_id': product.id, 'company_id': self.company.id})
        self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': product.id,
            'location_id': (location or self.stock_location).id,
            'lot_id': lot.id,
            'inventory_quantity': qty,
        }).action_apply_inventory()
        return lot

    def _stock_a(self):
        for name, qty in (('L-0101', 250), ('L-0102', 150), ('L-0103', 100)):
            self._stock(self.product_a, name, qty)

    def _make_mo(self, qty, bom=None):
        mo = self.env['mrp.production'].create({
            'product_id': self.product_b.id,
            'bom_id': (bom or self.bom).id,
            'product_qty': qty,
            'picking_type_id': self.warehouse.manu_type_id.id,
        })
        mo.action_confirm()
        mo.action_assign()
        return mo

    def _produce(self, mo, qty=None, **context):
        mo.qty_producing = qty if qty is not None else mo.product_qty
        mo._set_qty_producing()
        mo.move_raw_ids.picked = True
        return mo.with_context(**context).button_mark_done()

    def _b_stock(self):
        quants = self.env['stock.quant'].search([
            ('product_id', '=', self.product_b.id), ('location_id', 'child_of', self.warehouse.view_location_id.id)])
        return {quant.lot_id.name: quant.quantity for quant in quants}

    # ------------------------------------------------------------------
    # Lista de materiales
    # ------------------------------------------------------------------
    def test_bom_factor(self):
        bom = self._create_bom(self.product_b, self.product_a, 2.0, 1.0)
        self.assertEqual(bom.conversion_factor, 2.0)
        self.assertEqual(self.bom.conversion_factor, 1.0)

    def test_bom_rules(self):
        with self.assertRaises(ValidationError):  # dos componentes
            self.bom.bom_line_ids = [Command.create({'product_id': self.product_a.id, 'product_qty': 1})]
        other = self._create_product('Otro', 1.0)
        with self.assertRaises(ValidationError):  # componente sin lote
            self._create_bom(self.product_b, self.env['product.product'].create({
                'name': 'Sin lote', 'is_storable': True, 'tracking': 'none'}), 1.0, 1.0)
        with self.assertRaises(ValidationError):  # producto final sin lote
            self._create_bom(self.env['product.product'].create({
                'name': 'Final sin lote', 'is_storable': True, 'tracking': 'none'}), other, 1.0, 1.0)
        with self.assertRaises(ValidationError):  # subproductos
            self.bom.byproduct_ids = [Command.create({'product_id': other.id, 'product_qty': 1})]

    # ------------------------------------------------------------------
    # Conversión
    # ------------------------------------------------------------------
    def test_conversion_three_lots(self):
        self._stock_a()
        mo = self._make_mo(500)
        self._produce(mo)
        self.assertEqual(mo.state, 'done')
        self.assertEqual(self._b_stock(), {'L-0101': 250, 'L-0102': 150, 'L-0103': 100})
        lots = self.env['stock.lot'].search([('product_id', '=', self.product_b.id)])
        self.assertEqual(
            {lot.name: lot.origin_lot_id.name for lot in lots}, {'L-0101': 'L-0101', 'L-0102': 'L-0102', 'L-0103': 'L-0103'})
        self.assertEqual(
            lots.mapped('origin_lot_id.product_id'), self.product_a)
        # El valor que sale de A es el que entra a B.
        self.assertAlmostEqual(
            sum(mo.move_raw_ids.mapped('value')), sum(mo.move_finished_ids.mapped('value')), places=2)
        self.assertAlmostEqual(sum(mo.move_finished_ids.mapped('value')), 5000.0, places=2)

    def test_conversion_factor_two(self):
        bom = self._create_bom(self.product_b, self.product_a, 2.0, 1.0)
        self._stock_a()
        mo = self._make_mo(400, bom=bom)  # consume 200 de A
        self._produce(mo)
        self.assertEqual(mo.state, 'done')
        stock = self._b_stock()
        self.assertEqual(sum(stock.values()), 400)
        raw_lines = mo.move_raw_ids.move_line_ids
        for lot_name, qty in stock.items():
            lot_b = self.env['stock.lot'].search([('product_id', '=', self.product_b.id), ('name', '=', lot_name)])
            consumed = sum(raw_lines.filtered(lambda ml: ml.lot_id == lot_b.origin_lot_id).mapped('quantity'))
            self.assertEqual(qty, 2 * consumed)

    def test_prefix_and_suffix(self):
        self.bom.write({'conversion_lot_prefix': 'N-', 'conversion_lot_suffix': '-B'})
        self._stock(self.product_a, 'L-0101', 100)
        mo = self._make_mo(100)
        self._produce(mo)
        self.assertEqual(self._b_stock(), {'N-L-0101-B': 100})

    def test_existing_lot_is_reused(self):
        self._stock_a()
        existing = self._stock(self.product_b, 'L-0101', 50)
        mo = self._make_mo(500)
        self._produce(mo)
        self.assertEqual(self._b_stock()['L-0101'], 300)
        self.assertEqual(
            self.env['stock.lot'].search_count([('product_id', '=', self.product_b.id), ('name', '=', 'L-0101')]), 1)
        self.assertEqual(existing.origin_lot_id.name, 'L-0101')

    def test_lot_data_is_copied(self):
        lot_a = self._stock(self.product_a, 'L-0101', 100)
        lot_a.ref = 'REF-A'
        mo = self._make_mo(100)
        self._produce(mo)
        lot_b = self.env['stock.lot'].search([('product_id', '=', self.product_b.id)])
        self.assertEqual(lot_b.ref, 'REF-A')

    def test_partial_production_with_backorder(self):
        self._stock_a()
        mo = self._make_mo(500)
        self._produce(mo, 250, skip_backorder=True, mo_ids_to_backorder=mo.ids)
        self.assertEqual(mo.state, 'done')
        self.assertEqual(sum(self._b_stock().values()), 250)
        backorder = mo.production_group_id.production_ids - mo
        self.assertTrue(backorder)
        self.assertEqual(backorder.product_qty, 250)
        # El pendiente se produce después y completa los 500.
        backorder.action_assign()
        self._produce(backorder)
        self.assertEqual(sum(self._b_stock().values()), 500)

    def test_quantity_mismatch_is_blocked(self):
        self._stock_a()
        mo = self._make_mo(500)
        mo.qty_producing = 500
        mo.move_raw_ids.picked = True
        mo.move_raw_ids.move_line_ids[:1].quantity -= 50
        with self.assertRaises(UserError):
            mo.with_context(skip_consumption=True).button_mark_done()
        self.assertEqual(self._b_stock(), {})

    def test_only_consumed_lots_generate_lots(self):
        self._stock_a()
        mo = self._make_mo(300)
        self._produce(mo)
        stock = self._b_stock()
        self.assertEqual(sum(stock.values()), 300)
        self.assertEqual(
            set(stock), set(mo.move_raw_ids.move_line_ids.mapped('lot_id.name')))
        self.assertFalse(self.env['stock.lot'].search([
            ('product_id', '=', self.product_b.id), ('name', 'not in', list(stock))]))

    def test_normal_bom_is_unchanged(self):
        normal = self._create_bom(self.product_b, self.product_a, 1.0, 1.0, is_lot_conversion=False)
        self._stock(self.product_a, 'L-0101', 100)
        mo = self._make_mo(100, bom=normal)
        lot = self.env['stock.lot'].create({
            'name': 'MANUAL-1', 'product_id': self.product_b.id, 'company_id': self.company.id})
        mo.lot_producing_ids = lot
        self._produce(mo)
        self.assertEqual(mo.state, 'done')
        self.assertEqual(self._b_stock(), {'MANUAL-1': 100})
        self.assertFalse(lot.origin_lot_id)

    def test_cost_per_lot_when_lot_valuated(self):
        self.product_a.lot_valuated = True
        self.product_b.lot_valuated = True
        lot_1 = self._stock(self.product_a, 'L-0101', 100)
        lot_2 = self._stock(self.product_a, 'L-0102', 100)
        lot_1.standard_price = 10.0
        lot_2.standard_price = 30.0
        mo = self._make_mo(200)
        self._produce(mo)
        self.assertEqual(mo.state, 'done')
        lots_b = self.env['stock.lot'].search([('product_id', '=', self.product_b.id)])
        self.assertEqual(
            {lot.name: lot.standard_price for lot in lots_b}, {'L-0101': 10.0, 'L-0102': 30.0})

    def _a_stock(self):
        quants = self.env['stock.quant'].search([
            ('product_id', '=', self.product_a.id), ('location_id', 'child_of', self.warehouse.view_location_id.id)])
        return {quant.lot_id.name: quant.quantity for quant in quants if quant.quantity}

    def test_cancel_before_done_generates_nothing(self):
        self._stock_a()
        mo = self._make_mo(500)
        mo.action_cancel()
        self.assertEqual(mo.state, 'cancel')
        self.assertEqual(self.env['stock.lot'].search_count([('product_id', '=', self.product_b.id)]), 0)
        self.assertEqual(self._a_stock(), {'L-0101': 250, 'L-0102': 150, 'L-0103': 100})

    def test_cancel_after_opening_production_leaves_no_unused_lot(self):
        self._stock_a()
        mo = self._make_mo(500)
        mo.pre_button_mark_done()  # crea el lote provisional del producto final
        self.assertTrue(mo.lot_producing_ids)
        mo.action_cancel()
        self.assertEqual(mo.state, 'cancel')
        self.assertEqual(self.env['stock.lot'].search_count([('product_id', '=', self.product_b.id)]), 0)

    def test_three_steps_manufacturing(self):
        """Flujo de Arthome: trasladar componentes a Pre-Production, producir y almacenar desde Post-Production."""
        self.warehouse.manufacture_steps = 'pbm_sam'
        self._stock_a()
        mo = self._make_mo(500)
        pick = mo.picking_ids.filtered(lambda p: p.picking_type_id == self.warehouse.pbm_type_id)
        self.assertTrue(pick)
        pick.action_assign()
        pick.move_ids.picked = True
        pick.button_validate()
        self.assertEqual(pick.state, 'done')
        mo.action_assign()
        self._produce(mo)
        self.assertEqual(mo.state, 'done')
        store = mo.picking_ids.filtered(lambda p: p.picking_type_id == self.warehouse.sam_type_id)
        self.assertTrue(store)
        store.action_assign()
        store.move_ids.picked = True
        store.button_validate()
        self.assertEqual(store.state, 'done')
        quants = self.env['stock.quant'].search([
            ('product_id', '=', self.product_b.id), ('location_id', '=', self.stock_location.id)])
        self.assertEqual({q.lot_id.name: q.quantity for q in quants}, {'L-0101': 250, 'L-0102': 150, 'L-0103': 100})

    def test_unbuild_returns_lots(self):
        self._stock_a()
        mo = self._make_mo(500)
        self._produce(mo)
        self.assertEqual(self._a_stock(), {})
        for lot_name, qty in (('L-0101', 250), ('L-0102', 150), ('L-0103', 100)):
            lot_b = self.env['stock.lot'].search([('product_id', '=', self.product_b.id), ('name', '=', lot_name)])
            unbuild = self.env['mrp.unbuild'].create({
                'mo_id': mo.id, 'product_id': self.product_b.id, 'bom_id': self.bom.id,
                'product_qty': qty, 'product_uom_id': self.product_b.uom_id.id, 'lot_id': lot_b.id,
                'location_id': self.stock_location.id, 'location_dest_id': self.stock_location.id,
            })
            unbuild.action_unbuild()
        self.assertEqual(self._b_stock(), {'L-0101': 0, 'L-0102': 0, 'L-0103': 0})
        self.assertEqual(self._a_stock(), {'L-0101': 250, 'L-0102': 150, 'L-0103': 100})

    # ------------------------------------------------------------------
    # Multicompañía
    # ------------------------------------------------------------------
    def test_multicompany(self):
        company_2 = self._create_company(name='Segunda compañía')
        product_a2 = self._create_product('A2', 1.0, company=company_2)
        product_b2 = self._create_product('B2', 0.0, company=company_2)
        lot_a1 = self._stock(self.product_a, 'L-0101', 10)
        lot_b2 = self.env['stock.lot'].create({
            'name': 'X', 'product_id': product_b2.id, 'company_id': company_2.id})
        lot_a2 = self.env['stock.lot'].create({
            'name': 'X', 'product_id': product_a2.id, 'company_id': company_2.id})
        # Lectura y creación cruzadas bloqueadas por check_company.
        with self.assertRaises(UserError):
            lot_b2.origin_lot_id = lot_a1
        lot_b2.origin_lot_id = lot_a2
        self.assertEqual(lot_b2.origin_lot_id, lot_a2)
        # Un usuario de una sola compañía no ve los lotes de la otra.
        user_1 = self.env['res.users'].create({
            'name': 'Usuario compañía 1', 'login': 'user_c1_lot_conversion',
            'company_id': self.company.id, 'company_ids': [Command.set(self.company.ids)],
            'group_ids': [Command.set([
                self.env.ref('base.group_user').id, self.env.ref('stock.group_stock_manager').id])],
        })
        lots_visible = self.env['stock.lot'].with_user(user_1).search([])
        self.assertIn(lot_a1, lots_visible)
        self.assertNotIn(lot_b2, lots_visible)
        with self.assertRaises(AccessError):
            lot_b2.with_user(user_1).read(['origin_lot_id'])
        # Con ambas compañías activas se ve todo.
        user_1.write({'company_ids': [Command.set((self.company | company_2).ids)]})
        lots_both = self.env['stock.lot'].with_user(user_1).with_context(
            allowed_company_ids=(self.company | company_2).ids).search([])
        self.assertIn(lot_a1, lots_both)
        self.assertIn(lot_b2, lots_both)
