# -*- coding: utf-8 -*-
import json
from datetime import date

from odoo import fields
from odoo.tests import TransactionCase, tagged

from ..models.gf_tools import add_months, month_end, month_start


@tagged('post_install', '-at_install')
class TestEngine(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Engine = cls.env['gf.engine'].with_context(gf_cache={})
        Account = cls.env['account.account'].with_company(cls.company)
        cls.income = Account.search([('company_ids', 'in', cls.company.id), ('account_type', '=', 'income')], limit=1)
        cls.expense = Account.search([('company_ids', 'in', cls.company.id), ('account_type', '=', 'expense')], limit=1)
        cls.bank = Account.search([('company_ids', 'in', cls.company.id), ('account_type', '=', 'asset_cash')], limit=1)
        cls.journal = cls.env['account.journal'].search([('company_id', '=', cls.company.id), ('type', '=', 'general')], limit=1)
        cls.month = add_months(month_start(fields.Date.today()), -1)
        cls.env['gf.rubro.mapping']._generate_default_mapping(cls.company)
        cls.env['gf.cube.line']._rebuild(cls.company, full=True)

    def _entry(self, day, amount, account):
        move = self.env['account.move'].create({
            'move_type': 'entry', 'date': day, 'journal_id': self.journal.id,
            'line_ids': [(0, 0, {'account_id': self.bank.id, 'debit': amount, 'credit': 0.0, 'name': 'test'}),
                         (0, 0, {'account_id': account.id, 'debit': 0.0, 'credit': amount, 'name': 'test'})],
        })
        move.action_post()
        return move

    def test_selector_de_modelos(self):
        """gf.engine no debe pisar BaseModel._check_access: tumbaba el selector de modelos."""
        env = self.env(user=self.env.ref('base.user_admin'))
        self.assertTrue(env['ir.model'].get_available_models())
        env['gf.engine'].has_access('read')

    def test_net_income_matches_accounting(self):
        """The net income of the engine equals income − expenses of the posted journal items."""
        self._entry(self.month, 1000000.0, self.income)
        data = self.Engine.with_context(gf_cache={})._load(self.company)
        engine_value = data.pl_month(self.month, actual=True)['utilidad_neta']
        excluded = self.company.gf_excluded_journal_ids.ids
        domain = [('company_id', '=', self.company.id), ('parent_state', '=', 'posted'),
                  ('date', '>=', self.month), ('date', '<=', month_end(self.month)),
                  ('account_id.internal_group', 'in', ('income', 'expense'))]
        if excluded:
            domain.append(('journal_id', 'not in', excluded))
        [(balance,)] = self.env['account.move.line']._read_group(domain, aggregates=['balance:sum'])
        self.assertAlmostEqual(engine_value, -(balance or 0.0), places=2)

    def test_balance_sheet_balances(self):
        self._entry(self.month, 500000.0, self.income)
        data = self.Engine.with_context(gf_cache={})._load(self.company)
        v = self.Engine._variables(data, self.month)
        self.assertAlmostEqual(v['activo_total'], v['pasivo_total'] + v['patrimonio'], delta=1.0)

    def test_incremental_cube(self):
        before = self.Engine.with_context(gf_cache={})._load(self.company).pl_month(self.month, actual=True)['ventas']
        self._entry(self.month, 250000.0, self.income)
        self.company.gf_cube_last_build = fields.Datetime.subtract(fields.Datetime.now(), hours=1)
        after = self.Engine.with_context(gf_cache={})._load(self.company).pl_month(self.month, actual=True)['ventas']
        self.assertAlmostEqual(after - before, 250000.0, places=2)

    def test_dashboard_and_variance(self):
        self._entry(add_months(self.month, -1), 300000.0, self.income)
        self._entry(self.month, 800000.0, self.income)
        dashboard = self.Engine.get_dashboard(self.company.id, self.month.strftime('%Y-%m'))
        self.assertTrue(dashboard['kpis'])
        self.assertIn('score', dashboard['health'])
        result = self.Engine._explain_variance(self.company, 'utilidad_neta', self.month, month_end(self.month))
        total = sum(r['variacion'] for r in result['por_rubro'])
        self.assertAlmostEqual(total, result['variacion'], delta=1.0)
        self.assertTrue(result['enlace_detalle'].startswith('/odoo/gf.drill/'))

    def test_drill_opens_lines(self):
        """A drill link evaluates its stored domain (with dates) and adds up the journal items behind the figure."""
        self._entry(self.month, 700000.0, self.income)
        drill = self.Engine._make_drill(self.company, 'Ingresos', self.month, month_end(self.month),
                                        account_ids=[self.income.id])
        self.assertTrue(drill.line_count)
        self.assertAlmostEqual(drill.total, sum(drill.line_ids.mapped('balance')), places=2)
        self.assertEqual(drill.action_open_lines()['res_model'], 'account.move.line')

    def test_investment(self):
        inv = self.env['gf.investment'].create({
            'name': 'Máquina', 'amount': 100000000.0, 'useful_life': 5, 'annual_savings': 40000000.0,
            'discount_rate': 12.0, 'tax_rate': 35.0, 'date': date.today()})
        inv.action_compute()
        self.assertGreater(inv.npv_value, 0)
        self.assertGreater(inv.irr_value, 12.0)
        self.assertEqual(len(inv.year_ids), 5)
        self.assertTrue(inv.result_html)

    def test_scenario_and_query(self):
        self._entry(self.month, 900000.0, self.income)
        scenario = self.env['gf.scenario'].create({'name': 'Precios +5 %', 'var_precio': 5.0})
        self.assertGreaterEqual(scenario.utilidad_escenario, scenario.utilidad_base)
        query = self.env['gf.query'].create({'name': 'Ventas', 'measure': 'ventas', 'group_by': 'mes'})
        self.assertTrue(query.chart_data['labels'])
        self.assertTrue(query.saveable)

    def test_ai_tools(self):
        self._entry(self.month, 700000.0, self.income)
        tools = self.env['gf.ai.tools'].with_context(gf_tool_results=[])
        result = json.loads(tools._ai_tool_indicadores(periodo=self.month.strftime('%Y-%m')))
        self.assertTrue(result['ok'], result)
        result = json.loads(tools._ai_tool_explicar_variacion(concepto='ventas', periodo_desde=self.month.strftime('%Y-%m')))
        self.assertTrue(result['ok'], result)
        result = json.loads(tools._ai_tool_detalle(concepto='no_existe'))
        self.assertFalse(result['ok'])
        self.assertTrue(self.env['gf.ai.log'].search_count([('kind', '=', 'tool')]))
