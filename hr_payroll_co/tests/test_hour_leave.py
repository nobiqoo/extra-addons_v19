# -*- coding: utf-8 -*-
from odoo.exceptions import ValidationError
from odoo.tests import Form, tagged

from .common import HourLeaveCommon


@tagged('post_install', '-at_install')
class TestHourLeave(HourLeaveCommon):

    def test_amount(self):
        leave = self.create_leave()
        self.assertEqual(leave.employee_id, self.employee)
        self.assertEqual(leave.company_id, self.contract.company_id)
        self.assertEqual(leave.state, 'draft')
        self.assertEqual(leave.period_id, self.period)
        self.assertTrue(leave.name.startswith('AUH-'))
        self.assertEqual(leave.qty, 2)
        self.assertAlmostEqual(leave.hour_value, 11904.76, 2)
        self.assertAlmostEqual(leave.amount, 23809.52, 2)

    def test_fraction(self):
        self.assertEqual(self.create_leave(end=10.5).qty, 1.5)

    def test_effective_working_hours(self):
        june = self.create_leave('2026-06-10')
        july = self.create_leave('2026-07-10')
        self.assertAlmostEqual(june.hour_value, 2500000 / 220, 2)
        self.assertAlmostEqual(july.hour_value, 2500000 / 210, 2)

    def test_effective_value_months_and_years(self):
        """Octubre es posterior a julio, y sin línea del año se usa la última anterior."""
        self.set_variable('MAX_HOURS_WORK', {('2026', '7'): 210, ('2026', '10'): 200})
        self.assertAlmostEqual(self.create_leave('2026-09-30').hour_value, 2500000 / 210, 2)
        self.assertAlmostEqual(self.create_leave('2026-11-10').hour_value, 2500000 / 200, 2)
        self.assertAlmostEqual(self.create_leave('2027-01-05').hour_value, 2500000 / 200, 2)

    def test_missing_working_hours(self):
        self.set_variable('MAX_HOURS_WORK', {('2027', '2'): 210})
        with self.assertRaisesRegex(ValidationError, 'MAX_HOURS_WORK'):
            self.create_leave().flush_recordset()

    def test_invalid_times(self):
        for start, end in ((9, 9), (11, 9), (-1, 5), (20, 25)):
            with self.assertRaises(ValidationError), self.env.cr.savepoint():
                self.create_leave(start=start, end=end)

    def test_recompute_only_in_draft(self):
        leave = self.create_leave()
        leave.time_end = 12
        self.assertEqual(leave.qty, 3)
        self.assertAlmostEqual(leave.amount, 35714.29, 2)
        leave.date_start = '2026-06-10'
        self.assertAlmostEqual(leave.amount, 34090.91, 2)
        self.assertEqual(leave.period_id, self.period_june)
        leave.to_confirm()
        leave.to_validated()
        self.assertEqual(leave.state, 'validated')
        leave.date_start = '2027-01-05'
        self.assertAlmostEqual(leave.amount, 34090.91, 2)

    def test_form(self):
        form = Form(self.env['hr.hour.leave'])
        form.contract_id = self.contract
        form.date_start = '2027-01-05'
        form.time_start = 9
        form.time_end = 11
        form.hour_leave_type_id = self.paid_type
        self.assertAlmostEqual(form.amount, 23809.52, 2)
        leave = form.save()
        self.assertEqual(leave.employee_id, self.employee)
        self.assertAlmostEqual(leave.amount, 23809.52, 2)

    def test_overlap(self):
        leaves = self.create_leave() | self.create_leave(start=10, end=12)
        leaves.to_confirm()
        with self.assertRaisesRegex(ValidationError, 'se cruza'):
            leaves.to_validated()

    def test_consecutive_do_not_overlap(self):
        leaves = self.create_leave() | self.create_leave(start=11, end=12)
        leaves.to_confirm()
        leaves.to_validated()
        self.assertEqual(set(leaves.mapped('state')), {'validated'})

    def test_validate_without_period(self):
        leave = self.create_leave('2027-03-05')
        leave.to_confirm()
        with self.assertRaisesRegex(ValidationError, 'periodo'):
            leave.to_validated()

    def test_payslip_paid_leave(self):
        """Remunerada: el básico baja, el permiso sale aparte y el neto no cambia."""
        draft = self.create_leave('2027-01-06')
        leave = self.create_leave()
        leave.to_confirm()
        leave.to_validated()
        payslip = self.create_payslip()
        for _i in range(2):  # recalcular no duplica
            lines = self.compute(payslip)
            self.assertNotIn(draft, lines)
            self.assertEqual(len(payslip.payslip_line_ids.filtered('hour_leave_id')), 1)
            self.assertEqual(lines[leave].total, 23810)
            self.assertEqual(lines[leave].qty, 2)
            self.assertEqual(lines[leave].category, 'o_rights')
            self.assertEqual(lines['BASICO'].total, 1250000 - 23810)
            self.assertEqual(lines['BASICO'].qty, 15)
            self.assertEqual(lines['NETO'].total, 1250000)

        payslip.to_paid()
        self.assertEqual(leave.state, 'paid')
        self.assertEqual(draft.state, 'draft')
        move_line = payslip.move_id.line_ids.filtered(lambda l: l.account_id == self.accounts['PERD'])
        self.assertEqual(move_line.debit, 23810)
        leave.to_draft()
        self.assertEqual(leave.state, 'paid')

        # Otra nómina del mismo periodo no devuelve lo descontado del básico
        lines = self.compute(self.create_payslip())
        self.assertFalse(lines['BASICO'].total)

        payslip.to_draft()
        self.assertEqual(leave.state, 'validated')

    def test_payslip_unpaid_leave(self):
        leave = self.create_leave(leave_type=self.unpaid_type)
        leave.to_confirm()
        leave.to_validated()
        payslip = self.create_payslip()
        lines = self.compute(payslip)
        self.assertEqual(lines['BASICO'].total, 1250000)
        self.assertEqual(lines[leave].total, 23810)
        self.assertEqual(lines['NETO'].total, 1250000 - 23810)
        payslip.to_paid()
        move_line = payslip.move_id.line_ids.filtered(lambda l: l.account_id == self.accounts['DEDC'])
        self.assertEqual(move_line.credit, 23810)

    def test_payslip_type_without_category(self):
        self.payslip_type.hour_leave_types_ids = False
        leave = self.create_leave()
        leave.to_confirm()
        leave.to_validated()
        lines = self.compute(self.create_payslip())
        self.assertNotIn(leave, lines)
        self.assertEqual(lines['BASICO'].total, 1250000)

    def test_day_leave_unchanged(self):
        """Las ausencias por días se siguen liquidando igual."""
        leave_type = self.env['hr.leave.type'].create({
            'name': 'Licencia no remunerada', 'code': 'TLICNR', 'category': 'o_rights',
            'category_type': 'NO_PAY'})
        self.payslip_type.leave_types_ids = leave_type
        leave = self.env['hr.leave'].create({
            'contract_id': self.contract.id, 'employee_id': self.employee.id,
            'date_start': '2027-01-05', 'date_end': '2027-01-05', 'leave_type_id': leave_type.id})
        leave.to_confirm()
        leave.to_validated()
        payslip = self.create_payslip()
        lines = self.compute(payslip)
        self.assertEqual(lines['BASICO'].qty, 14)
        self.assertEqual(lines['BASICO'].total, round(2500000 / 30 * 14))
