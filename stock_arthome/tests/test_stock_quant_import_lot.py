# -*- coding: utf-8 -*-

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestStockQuantImportLot(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.location = cls.env['stock.warehouse'].search(
            [('company_id', '=', cls.env.company.id)], limit=1).lot_stock_id
        Product = cls.env['product.product']
        cls.products = Product.create([
            {'name': 'Lote repetido %s' % i, 'default_code': 'LR-%s' % i, 'is_storable': True, 'tracking': 'lot'}
            for i in range(4)
        ])
        cls.product_no_lot = Product.create({'name': 'Lote repetido sin lote', 'is_storable': True, 'tracking': 'lot'})
        cls.product_untracked = Product.create({'name': 'Lote repetido sin seguimiento', 'is_storable': True})
        cls.lots = cls.env['stock.lot'].create([
            {'name': '000031', 'product_id': product.id, 'company_id': cls.env.company.id}
            for product in cls.products
        ])

    def _import(self, rows):
        fields = ['location_id', 'product_id', 'lot_id', 'inventory_quantity']
        data = [[self.location.display_name, product.name, lot, qty] for product, lot, qty in rows]
        return self.env['stock.quant'].with_context(import_file=True).load(fields, data)

    def test_same_lot_name_in_several_products(self):
        result = self._import([(product, '000031', '10') for product in self.products])
        self.assertFalse(result['messages'])
        quants = self.env['stock.quant'].browse(result['ids'])
        self.assertEqual(len(quants), 4)
        for product, lot in zip(self.products, self.lots):
            quant = quants.filtered(lambda q: q.product_id == product)
            self.assertEqual(quant.lot_id, lot)
            self.assertEqual(quant.inventory_quantity, 10)
        quants.action_apply_inventory()
        self.assertEqual(self.products[0].with_context(location=self.location.id).qty_available, 10)

    def test_lot_created_for_row_product(self):
        result = self._import([
            (self.product_no_lot, '000031', '7'),
            (self.products[0], 'NUEVO-01', '3'),
            (self.product_untracked, '', '5'),
        ])
        self.assertFalse(result['messages'])
        quants = self.env['stock.quant'].browse(result['ids'])
        lot = quants.filtered(lambda q: q.product_id == self.product_no_lot).lot_id
        self.assertEqual((lot.name, lot.product_id), ('000031', self.product_no_lot))
        lot = quants.filtered(lambda q: q.product_id == self.products[0]).lot_id
        self.assertEqual((lot.name, lot.product_id), ('NUEVO-01', self.products[0]))
        self.assertFalse(quants.filtered(lambda q: q.product_id == self.product_untracked).lot_id)
        self.assertEqual(self.env['stock.lot'].search_count([('name', '=', '000031')]), 5)
