# -*- coding: utf-8 -*-
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestBudgetSimulation(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.brand = cls.env['product.brand'].create({'name': 'Eurostyle Home'})
        cls.vendor = cls.env['res.partner'].create({'name': 'Proveedor tela'})
        cls.customer = cls.env['res.partner'].create({'name': 'Almacén Cliente'})
        cls.categ = cls.env['product.category'].create({'name': 'Muebles presupuesto'})
        cls.fabric = cls.env['product.product'].create({
            'name': 'Tela presupuesto', 'is_storable': True, 'standard_price': 10, 'dp_replenish_multiple': 50,
            'seller_ids': [Command.create({'partner_id': cls.vendor.id, 'delay': 15, 'price': 10, 'min_qty': 100})],
        })
        cls.sofa = cls.env['product.product'].create({
            'name': 'Sofá presupuesto', 'is_storable': True, 'list_price': 1000, 'categ_id': cls.categ.id,
            'product_brand_id': cls.brand.id,
        })
        cls.chair = cls.env['product.product'].create({
            'name': 'Silla presupuesto', 'is_storable': True, 'list_price': 250, 'categ_id': cls.categ.id,
            'product_brand_id': cls.brand.id,
            'seller_ids': [Command.create({'partner_id': cls.vendor.id, 'delay': 10, 'price': 100})],
        })
        cls.env['mrp.bom'].create({
            'product_tmpl_id': cls.sofa.product_tmpl_id.id, 'product_qty': 1, 'produce_delay': 8,
            'bom_line_ids': [Command.create({'product_id': cls.fabric.id, 'product_qty': 4})],
        })
        # Sales mix of the brand: 30 sofas at 1000 and 120 chairs at 250 (equal value)
        for product, qty in ((cls.sofa, 30), (cls.chair, 120)):
            order = cls.env['sale.order'].create({
                'partner_id': cls.customer.id, 'warehouse_id': cls.warehouse.id,
                'order_line': [Command.create({'product_id': product.id, 'product_uom_qty': qty,
                                               'price_unit': product.list_price})],
            })
            order.action_confirm()
            order.date_order = fields.Datetime.now() - timedelta(days=40)
        cls.month = fields.Date.today().replace(day=1) + relativedelta(months=1)
        cls.budget = cls.env['demand.planning.budget'].create({
            'name': 'Presupuesto 2027', 'date_from': cls.month, 'date_to': cls.month + relativedelta(months=2),
            'line_ids': [
                # By brand and customer, in value: half the value to each product by the mix
                Command.create({'date': cls.month, 'partner_id': cls.customer.id, 'brand_id': cls.brand.id,
                                'amount': 20000}),
                # By product, in units
                Command.create({'date': cls.month + relativedelta(months=1), 'product_id': cls.sofa.id, 'qty': 5}),
            ],
        })

    def test_budget_to_products(self):
        demand = self.budget._product_demand()
        # 20000 split by value share (50/50) and turned into units with the average price
        self.assertAlmostEqual(demand[(self.sofa, self.month)][0], 10.0)
        self.assertAlmostEqual(demand[(self.chair, self.month)][0], 40.0)
        self.assertAlmostEqual(demand[(self.sofa, self.month + relativedelta(months=1))][0], 5.0)

    def test_simulation_and_scenario(self):
        action = self.budget.action_simulate()
        simulation = self.env['demand.planning.simulation'].browse(action['res_id'])
        fabric = simulation.line_ids.filtered(lambda l: l.product_id == self.fabric)
        sofa = simulation.line_ids.filtered(lambda l: l.product_id == self.sofa)
        chair = simulation.line_ids.filtered(lambda l: l.product_id == self.chair)
        self.assertEqual(set(sofa.mapped('kind')), {'manufacture'})
        self.assertEqual(set(chair.mapped('kind')), {'purchase'})
        # Fabric: 4 per sofa. The sofas of both months start production 8 days before their month,
        # so all the fabric (10 + 5 sofas) is needed in the first month: at least the vendor
        # minimum, rounded to multiples of 50
        first = fabric.sorted('date_need')[0]
        self.assertAlmostEqual(first.qty_gross, 60.0)
        self.assertEqual(first.qty, 100.0)
        self.assertEqual(first.date_release, first.date_need - timedelta(days=15))
        self.assertTrue(all(line.qty % 50 == 0 for line in fabric))
        self.assertFalse(self.env['purchase.order'].search_count([('origin', '=', simulation.name)]))

        wizard = self.env['demand.planning.budget.scenario'].create({
            'budget_id': self.budget.id, 'version': 'Optimista', 'factor_percent': 20})
        scenario = self.env['demand.planning.budget'].browse(wizard.action_create()['res_id'])
        self.assertAlmostEqual(scenario.amount_total, self.budget.amount_total * 1.2)
        self.assertEqual(scenario.parent_id, self.budget)
        self.assertAlmostEqual(scenario._product_demand()[(self.sofa, self.month)][0], 12.0)

    def test_confirmed_budget_is_frozen(self):
        self.budget.action_confirm()
        with self.assertRaises(UserError):
            self.budget.line_ids[:1].amount = 1
        with self.assertRaises(UserError):
            self.budget.date_to = self.month
