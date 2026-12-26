from unittest.mock import patch

from odoo.tests import tagged

from odoo.addons.stock_account.tests.common import TestStockValuationCommon


@tagged('post_install', '-at_install')
class TestStockConsumptionAnalyticAccount(TestStockValuationCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.loss_account = cls.env['account.account'].create({
            'name': 'Loss Account', 'code': '510501', 'account_type': 'expense',
        })
        cls.cost_sale_account = cls.env['account.account'].create({
            'name': 'Cost of Sale Account', 'code': '520501', 'account_type': 'expense',
        })
        cls.cost_operation_account = cls.env['account.account'].create({
            'name': 'Cost of Operation Account', 'code': '720501', 'account_type': 'expense',
        })
        cls.inventory_location.valuation_account_id = cls.loss_account
        cls.product = cls.product_standard_auto
        cls.product.product_tmpl_id.with_company(cls.company).write({
            'property_account_expense_id': cls.loss_account.id,
            'property_account_cost_sale_id': cls.cost_sale_account.id,
            'property_account_cost_operation_id': cls.cost_operation_account.id,
        })
        cls.plan = cls.env['account.analytic.plan'].search([
            ('account_accountant_identifier', '=', True), ('parent_id', '=', False),
        ], limit=1) or cls.env['account.analytic.plan'].create({
            'name': 'Cost Centers', 'account_accountant_identifier': True,
        })
        cls.analytic_cost_sale = cls.env['account.analytic.account'].create({
            'name': 'CC Cost of Sale', 'plan_id': cls.plan.id, 'account_type': 'cost_sale',
        })
        cls.other_plan = cls.env['account.analytic.plan'].create({'name': 'Other Plan'})
        cls.analytic_no_identifier = cls.env['account.analytic.account'].create({
            'name': 'No identifier', 'plan_id': cls.other_plan.id, 'account_type': 'cost_sale',
        })

    def setUp(self):
        super().setUp()
        self._make_in_move(self.product, 10, unit_cost=10)

    def _consume(self, distribution, quantity=1, **kwargs):
        with patch.object(
            type(self.env['stock.move']), '_get_analytic_distribution', lambda move: distribution,
        ):
            move = self._make_out_move(
                self.product, quantity, location_dest_id=self.inventory_location.id, **kwargs)
        return move.account_move_id.line_ids

    def test_consumption_uses_analytic_type_account(self):
        lines = self._consume({str(self.analytic_cost_sale.id): 100})
        debit = lines.filtered(lambda line: line.debit)
        self.assertEqual(debit.account_id, self.cost_sale_account)
        self.assertEqual(lines.filtered(lambda line: line.credit).account_id, self.account_stock_valuation)

    def test_consumption_without_identifier_keeps_loss_account(self):
        lines = self._consume({str(self.analytic_no_identifier.id): 100})
        self.assertEqual(lines.filtered(lambda line: line.debit).account_id, self.loss_account)

    def test_consumption_without_distribution_keeps_loss_account(self):
        lines = self._consume({})
        self.assertEqual(lines.filtered(lambda line: line.debit).account_id, self.loss_account)

    def test_return_from_loss_location_uses_analytic_type_account(self):
        distribution = {str(self.analytic_cost_sale.id): 100}
        with patch.object(
            type(self.env['stock.move']), '_get_analytic_distribution', lambda move: distribution,
        ):
            move = self._make_in_move(
                self.product, 1, location_id=self.inventory_location.id)
        credit = move.account_move_id.line_ids.filtered(lambda line: line.credit)
        self.assertEqual(credit.account_id, self.cost_sale_account)
