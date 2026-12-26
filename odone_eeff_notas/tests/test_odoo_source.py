# -*- coding: utf-8 -*-
from odoo import Command
from odoo.fields import Date
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

SECTION_BY_GROUP = {'asset': 'asset', 'liability': 'liability', 'equity': 'equity', 'income': 'income',
                    'expense': 'expense'}


@tagged('post_install', '-at_install')
class TestFsOdooSource(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.company_data['company']
        cls.receivable = cls.company_data['default_account_receivable']
        cls.payable = cls.company_data['default_account_payable']
        cls.revenue = cls.company_data['default_account_revenue']
        cls.expense = cls.company_data['default_account_expense']
        cls.bank = cls.company_data['default_journal_bank'].default_account_id
        Account = cls.env['account.account']
        cls.unaffected = Account.search([*Account._check_company_domain(company),
                                         ('account_type', '=', 'equity_unaffected')], limit=1)
        cls.equity = Account.create({'code': '370599', 'name': 'Resultados acumulados prueba',
                                     'account_type': 'equity'})
        cls.closing_journal = cls.env['account.journal'].create({'name': 'Cierre', 'code': 'CIE', 'type': 'general'})
        cls.misc_journal = cls.company_data['default_journal_misc']

        template = cls.env['odone.fs.template'].create({'name': 'EEFF Odoo', 'company_id': company.id})
        classifications = {}
        for account in (cls.bank, cls.receivable, cls.payable, cls.revenue, cls.expense, cls.unaffected, cls.equity):
            section = SECTION_BY_GROUP[account.internal_group]
            name = 'Efectivo y equivalentes' if account == cls.bank else {'asset': 'Deudores', 'liability': 'Proveedores', 'equity': 'Resultados acumulados',
                    'income': 'Ingresos', 'expense': 'Gastos'}[section]
            if name not in classifications:
                classifications[name] = cls.env['odone.fs.classification'].create({
                    'template_id': template.id, 'name': name, 'section': section})
            cls.env['odone.fs.mapping'].create({
                'template_id': template.id, 'code': account.code, 'classification_id': classifications[name].id})
        template._create_standard_structure()
        cls.template = template

    def _entry(self, date, lines, journal=None):
        move = self.env['account.move'].create({
            'move_type': 'entry',
            'date': date,
            'journal_id': (journal or self.misc_journal).id,
            'line_ids': [Command.create({'account_id': account.id, 'debit': max(amount, 0), 'credit': max(-amount, 0),
                                         'name': 'Prueba EEFF'})
                         for account, amount in lines],
        })
        move.action_post()
        return move

    def _report(self, excluded=None):
        report = self.env['odone.fs.report'].create({
            'name': 'EEFF Odoo', 'template_id': self.template.id, 'date_to': Date.to_date('2025-12-31'),
            'comparative_count': '1', 'source': 'odoo',
            'excluded_journal_ids': [Command.set(excluded.ids if excluded else [])],
        })
        report.action_calculate()
        return report

    def _value(self, report, code, index=0):
        return report.line_ids.filtered(lambda l: l.code == code)['amount_%s' % (index + 1)]

    def test_odoo_balances(self):
        """CA-04: balance accounts up to the cut-off, result accounts from the start date and the
        result of previous years added to the undistributed earnings; CA-05: closing journal excluded."""
        self._entry('2024-06-01', [(self.receivable, 1000), (self.revenue, -1000)])
        self._entry('2024-09-01', [(self.bank, 400), (self.receivable, -400)])
        self._entry('2025-03-01', [(self.receivable, 500), (self.revenue, -500)])
        self._entry('2025-04-01', [(self.expense, 200), (self.payable, -200)])
        self._entry('2026-01-15', [(self.receivable, 999), (self.revenue, -999)])  # after the cut-off
        # annual closing of 2025 in its own journal
        self._entry('2025-12-31', [(self.revenue, 500), (self.expense, -200), (self.equity, -300)],
                    journal=self.closing_journal)

        report = self._report(excluded=self.closing_journal)
        errors = report.issue_ids.filtered(lambda i: i.severity == 'error')
        self.assertFalse(errors, errors.mapped('name'))
        self.assertEqual(self._value(report, 'ERI_RESULTADO'), 300)
        self.assertEqual(self._value(report, 'ERI_RESULTADO', 1), 1000)
        self.assertEqual(self._value(report, 'ESF_TOTAL_ACTIVO'), 1500)
        unaffected = report.balance_ids.filtered(lambda b: b.account_id == self.unaffected)
        self.assertEqual(unaffected.balance_1, -1000)  # 2024 result carried to undistributed earnings
        self.assertFalse(unaffected.balance_2)
        self.assertEqual(len(report.issue_ids.filtered(lambda i: i.severity == 'ok')), 5)
        # the lock date is not set: warning, it does not block
        self.assertTrue(report.issue_ids.filtered(lambda i: i.category == 'lock'))

        # with the closing journal the result is zero, but the ESF still balances
        report = self._report()
        self.assertEqual(self._value(report, 'ERI_RESULTADO'), 0)
        failed = report.issue_ids.filtered(lambda i: i.category == 'check' and i.severity != 'ok')
        self.assertFalse(failed, failed.mapped('name'))
        action = report.balance_ids.filtered(lambda b: b.account_id == self.revenue).action_open_move_lines()
        lines = self.env['account.move.line'].search(action['domain'])
        self.assertEqual(sum(lines.mapped('balance')), 0)
