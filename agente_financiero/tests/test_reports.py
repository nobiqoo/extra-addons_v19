# -*- coding: utf-8 -*-
from odoo import fields
from odoo.tests import TransactionCase, tagged

from ..models.gf_tools import add_months, month_end, month_start


@tagged('post_install', '-at_install')
class TestGfReports(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Account = cls.env['account.account'].with_company(cls.company)
        domain = [('company_ids', 'in', cls.company.id)]
        cls.income = Account.search(domain + [('account_type', '=', 'income')], limit=1)
        cls.expense = Account.search(domain + [('account_type', '=', 'expense')], limit=1)
        cls.bank = Account.search(domain + [('account_type', '=', 'asset_cash')], limit=1)
        cls.receivable = Account.search(domain + [('account_type', '=', 'asset_receivable')], limit=1)
        cls.journal = cls.env['account.journal'].search([('company_id', '=', cls.company.id), ('type', '=', 'general')], limit=1)
        cls.month = add_months(month_start(fields.Date.today()), -1)
        cls.env['gf.rubro.mapping']._generate_default_mapping(cls.company)
        cls.partner = cls.env['res.partner'].create({'name': 'Cliente informes'})
        # Sale on credit, partial collection and an expense paid in cash
        cls._entry(cls.receivable, cls.income, 5000000.0, partner=cls.partner)
        cls._entry(cls.bank, cls.receivable, 2000000.0, partner=cls.partner)
        cls._entry(cls.expense, cls.bank, 1200000.0)

    @classmethod
    def _entry(cls, debit_account, credit_account, amount, partner=None):
        move = cls.env['account.move'].create({
            'move_type': 'entry', 'date': cls.month, 'journal_id': cls.journal.id,
            'line_ids': [
                (0, 0, {'account_id': debit_account.id, 'debit': amount, 'credit': 0.0, 'name': 'gf',
                        'partner_id': partner and partner.id}),
                (0, 0, {'account_id': credit_account.id, 'debit': 0.0, 'credit': amount, 'name': 'gf',
                        'partner_id': partner and partner.id}),
            ],
        })
        move.action_post()

    def _lines(self, xmlid, mode='range', unfold=False):
        report = self.env.ref(f'agente_financiero.{xmlid}')
        options = report.get_options({
            'date': {'date_from': fields.Date.to_string(self.month), 'date_to': fields.Date.to_string(month_end(self.month)),
                     'filter': 'custom', 'mode': mode},
            'unfold_all': unfold,
        })
        result = {}
        for line in report._get_lines(options):
            model, res_id = report._get_model_info_from_id(line['id'])
            if model == 'account.report.line' and not line['id'].endswith('total'):
                code = self.env['account.report.line'].browse(res_id).code
                result.setdefault(code, line['columns'][0]['no_format'] or 0.0)
            elif model == 'account.account':
                result.setdefault('accounts', []).append(line['columns'][0]['no_format'] or 0.0)
        return report, options, result

    def test_income_statement_matches_engine(self):
        _report, _options, lines = self._lines('gf_report_pl')
        engine = self.env['gf.engine'].with_context(gf_cache={})
        pl = engine._load(self.company).pl_month(self.month, actual=True)
        self.assertAlmostEqual(lines['ING'], pl['ventas'], places=2)
        self.assertAlmostEqual(lines['EBITDA'], pl['ebitda'], places=2)
        self.assertAlmostEqual(lines['UN'], pl['utilidad_neta'], places=2)

    def test_balance_sheet_balances(self):
        _report, _options, lines = self._lines('gf_report_bs', mode='single')
        self.assertAlmostEqual(lines['TA'], lines['TPP'], places=2)
        engine = self.env['gf.engine'].with_context(gf_cache={})
        variables = engine._variables(engine._load(self.company), self.month)
        self.assertAlmostEqual(lines['TA'], variables['activo_total'], places=2)
        self.assertAlmostEqual(lines['EFE'], variables['caja'], places=2)

    def test_cash_flow_reconciles_with_cash(self):
        _report, _options, lines = self._lines('gf_report_cf')
        self.assertAlmostEqual(lines['EFI'], lines['EBA'], places=2)
        self.assertAlmostEqual(lines['VAR'], lines['FO'] + lines['FI'] + lines['FF'], places=2)
        self.assertNotIn('DCF', lines)  # the reconciliation difference is zero, so the line is hidden

    def test_unfold_by_account_and_audit(self):
        report, options, lines = self._lines('gf_report_pl', unfold=True)
        self.assertTrue(lines.get('accounts'))
        expression = self.env.ref('agente_financiero.gf_pl_ing_balance')
        domain = report._get_expression_audit_aml_domain(expression, options)
        self.assertIn(self.income.id, domain[0][2])
        self.assertNotIn(self.expense.id, domain[0][2])

    def test_ebitda_model(self):
        _report, _options, lines = self._lines('gf_report_ebitda')
        self.assertAlmostEqual(lines['KTNO'], lines['CAR'] + lines['INVK'] - lines['PROK'], places=2)
        self.assertAlmostEqual(lines['FCL'], lines['EBI2'] - lines['IMPF'] - lines['VKTN'] - lines['CPXK'], places=2)
