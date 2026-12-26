# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.tests import TransactionCase

ACCOUNT_FIELDS = ('reg_adm_debit', 'reg_adm_credit')


class HourLeaveCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Los inserts masivos de la nómina hacen commit: se evita para no salir de la transacción
        commit_patch = patch('odoo.addons.utilities_collection.orm.commit_cursor')
        commit_patch.start()
        cls.addClassCleanup(commit_patch.stop)
        company = cls.company = cls.env.company
        partner = cls.env['res.partner'].create({
            'name': 'Empleado por horas', 'vat': '9912345601', 'email': 'empleado@example.com'})
        cls.employee = cls.env['hr.employee'].create({
            'partner_id': partner.id, 'name': 'Empleado por horas',
            'identification_id': '9912345601', 'work_email': 'empleado@example.com'})
        cls.contract_type = cls.env['hr.contract.type'].create({
            'name': 'Regular administrativo', 'term': 'indefinido', 'type_class': 'reg', 'section': 'adm'})
        cls.contract = cls.env['hr.contract'].create({
            'employee_id': cls.employee.id, 'state': 'open', 'date_start': '2026-01-01',
            'wage': 2500000, 'schedule_pay': 'BIWEEKLY', 'contract_type_id': cls.contract_type.id,
            'resource_calendar_id': company.resource_calendar_id.id})
        if not cls.contract.wage_history_ids:
            cls.env['wage.update.history'].create({
                'contract_id': cls.contract.id, 'date': '2026-01-01', 'wage': 2500000})
        cls.set_variable('MAX_HOURS_WORK', {('2026', '1'): 220, ('2026', '7'): 210, ('2027', '1'): 210})
        for code, value in (('SMMLV', 1750905), ('SUB_TRANS', 249095), ('UVT', 52374), ('TSDES', 6),
                            ('TRTEFTE', 0), ('ANNUAL_LIMIT_25P', 0), ('ANNUAL_LIMIT_40P', 0),
                            ('ACCAI_THRESHOLD', 0), ('FSOL', 0), ('FSUB', 0)):
            cls.set_variable(code, {('2025', '1'): value, ('2026', '1'): value, ('2027', '1'): value})
        cls.period_june = cls.create_period('2026-06-01', '2026-06-15', 'FIRST')
        cls.period_july = cls.create_period('2026-07-01', '2026-07-15', 'FIRST')
        cls.period = cls.create_period('2027-01-01', '2027-01-15', 'FIRST')

        cls.accounts = {}
        for code, account_type in (('BASD', 'expense'), ('PERD', 'expense'), ('DEDC', 'liability_current'),
                                   ('NETC', 'liability_current')):
            cls.accounts[code] = cls.env['account.account'].create({
                'name': code, 'code': f'99{len(cls.accounts)}77', 'account_type': account_type})
        cls.journal = cls.env['account.journal'].create({
            'name': 'Nómina prueba', 'code': 'NPRB', 'type': 'general'})
        cls.concepts = cls.env['hr.concept']
        for code, account in (('BASICO', 'BASD'), ('NETO', 'NETC')):
            concept = cls.env['hr.concept'].search([('code', '=', code)], limit=1)
            concept.write({field: cls.accounts[account].id for field in ACCOUNT_FIELDS})
            cls.concepts |= concept
        cls.paid_type = cls.create_type('Permiso remunerado', 'TPERREM', 'o_rights', 'PERD', True)
        cls.unpaid_type = cls.create_type('Permiso no remunerado', 'TPERNOR', 'deductions', 'DEDC', False)
        cls.payslip_type = cls.env['hr.payslip.type'].create({
            'name': 'Nómina prueba', 'category': 'NOM', 'concepts_ids': [(6, 0, cls.concepts.ids)],
            'hour_leave_types_ids': [(6, 0, (cls.paid_type | cls.unpaid_type).ids)]})

    @classmethod
    def set_variable(cls, code, values):
        variable = cls.env['economic.variable'].search([
            ('code', '=', code), ('company_id', '=', cls.company.id)], limit=1)
        if not variable:
            variable = cls.env['economic.variable'].create({'name': code, 'code': code})
        variable.variable_line_ids.unlink()
        cls.env['economic.variable.line'].create([
            {'variable_id': variable.id, 'year': year, 'month': month, 'value': value}
            for (year, month), value in values.items()])

    @classmethod
    def create_period(cls, start, end, biweekly):
        return cls.env['hr.period'].create({
            'name': f'{start} {end}', 'start': start, 'end': end,
            'type_period': 'BIWEEKLY', 'type_biweekly': biweekly, 'company_id': cls.company.id,
            'active': True, 'allow_create': True})

    @classmethod
    def create_type(cls, name, code, category, account, subtract):
        return cls.env['hr.hour.leave.type'].create({
            'name': name, 'code': code, 'category': category, 'subtract_from_basic': subtract,
            **{field: cls.accounts[account].id for field in ACCOUNT_FIELDS}})

    def create_leave(self, date='2027-01-05', start=9, end=11, leave_type=None, **vals):
        return self.env['hr.hour.leave'].create({
            'contract_id': self.contract.id, 'date_start': date, 'time_start': start, 'time_end': end,
            'hour_leave_type_id': (leave_type or self.paid_type).id, **vals})

    def create_payslip(self, period=None):
        return self.env['hr.payslip'].create({
            'contract_id': self.contract.id, 'employee_id': self.employee.id,
            'period_id': (period or self.period).id, 'payslip_type_id': self.payslip_type.id,
            'journal_id': self.journal.id, 'accounting_date': '2027-01-15',
            'liquidation_date': '2027-01-15'})

    def compute(self, payslip):
        self.env.flush_all()  # el cálculo consulta por SQL
        error = payslip.compute_slip()
        self.assertFalse(error, error)
        self.env.invalidate_all()
        return {line.hour_leave_id or line.concept_id.code: line for line in payslip.payslip_line_ids}
