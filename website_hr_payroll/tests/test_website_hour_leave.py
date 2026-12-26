# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.hr_payroll_co.tests.common import HourLeaveCommon


@tagged('post_install', '-at_install')
class TestWebsiteHourLeave(HourLeaveCommon, HttpCase):

    def submit(self, **values):
        data = {
            'identification_number': '9912345601', 'leave_date': '2027-01-05',
            'time_start': '09:00', 'time_end': '11:00', 'hour_leave_type': str(self.paid_type.id)}
        data.update(values)
        response = self.url_open('/hour-leave/form/hr.employee', data=data)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def leaves(self):
        return self.env['hr.hour.leave'].search([('contract_id', '=', self.contract.id)])

    def test_form_without_user(self):
        response = self.url_open('/employee/hour-leave')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Permiso remunerado', response.text)
        self.create_type('Cita médica', 'TCITA', 'o_rights', 'PERD', True)
        self.create_type('Interna', 'TINT', 'o_rights', 'PERD', True).allow_in_website = False
        text = self.url_open('/employee/hour-leave').text
        self.assertIn('Cita médica', text)
        self.assertNotIn('Interna', text)
        self.assertEqual(self.url_open('/hour-leave-success').status_code, 200)
        self.assertEqual(self.url_open('/employee/leave').status_code, 200)

    def test_register(self):
        result = self.submit()
        leave = self.leaves()
        self.assertEqual(result, {'id': leave.id})
        self.assertEqual(leave.state, 'draft')
        self.assertEqual(leave.employee_id, self.employee)
        self.assertAlmostEqual(leave.amount, 23809.52, 2)

    def test_errors(self):
        for values in ({'identification_number': '000'}, {'time_end': '09:00'}, {'time_end': '08:00'},
                       {'time_end': ''}, {'leave_date': 'x'}, {'hour_leave_type': ''}):
            self.assertIn('error', self.submit(**values), values)
        self.contract.state = 'close'
        self.assertIn('error', self.submit())
        self.assertFalse(self.leaves())

    def test_missing_working_hours(self):
        self.set_variable('MAX_HOURS_WORK', {})
        self.assertIn('MAX_HOURS_WORK', self.submit()['error'])
        self.assertFalse(self.leaves())

    def test_company_from_contract(self):
        """El sitio puede ser de otra compañía: se usa la categoría de la compañía del contrato."""
        other = self.env['res.company'].create({'name': 'Otra compañía'})
        other_type = self.env['hr.hour.leave.type'].create({
            'name': 'PERMISO REMUNERADO', 'code': 'TPERREM', 'category': 'o_rights', 'company_id': other.id})
        only_other = self.env['hr.hour.leave.type'].create({
            'name': 'Solo otra', 'code': 'TSOLO', 'category': 'o_rights', 'company_id': other.id})
        self.assertIn('id', self.submit(hour_leave_type=str(other_type.id)))
        self.assertEqual(self.leaves().hour_leave_type_id, self.paid_type)
        self.assertEqual(self.leaves().company_id, self.company)
        self.assertIn('error', self.submit(hour_leave_type=str(only_other.id)))

    def test_notifications(self):
        coach = self.env['hr.employee'].create({
            'name': 'Instructor', 'work_email': 'instructor@example.com',
            'partner_id': self.env['res.partner'].create({'name': 'Instructor', 'vat': '9912345602'}).id})
        self.employee.coach_id = coach
        payroll_user = new_test_user(
            self.env, 'nomina_horas', groups='base.group_user', email='nomina@example.com')
        self.company.write({
            'leave_notifier_website': True, 'leave_notifier_website_employee': True,
            'leave_notifier_payroll_users_website': True, 'payroll_users_ids': [(6, 0, payroll_user.ids)]})
        sent = []

        def send(mail_self, *args, **kwargs):
            sent.extend((mail.email_to, mail.subject, mail.body_html) for mail in mail_self)
            return True

        with patch.object(type(self.env['mail.mail']), 'send', send):
            self.submit()
        self.assertEqual({mail[0] for mail in sent},
                         {'instructor@example.com', 'empleado@example.com', 'nomina@example.com'})
        self.assertTrue(all('09:00 - 11:00' in mail[2] for mail in sent))
        bodies = ' '.join(self.leaves().message_ids.mapped(lambda m: str(m.body)))
        self.assertEqual(bodies.count('Correo de notificación enviado'), 3)

    def test_notification_failure_keeps_leave(self):
        self.company.leave_notifier_website_employee = True

        def fail(mail_self, *args, **kwargs):
            raise RuntimeError('SMTP')

        with patch.object(type(self.env['mail.mail']), 'send', fail), \
                self.assertLogs('odoo.addons.website_hr_payroll.models.hr_hour_leave', 'ERROR'):
            self.assertIn('id', self.submit())
        self.assertIn('No se pudo enviar', ' '.join(self.leaves().message_ids.mapped(lambda m: str(m.body))))

    def test_approval_flow(self):
        self.paid_type.enable_approval_flow = True
        leave = self.create_leave()
        sent = []
        template = type(self.env['mail.template'])
        with patch.object(template, 'send_mail', lambda t, res_id, **kw: sent.append(t.get_external_id()[t.id])):
            leave.notify_to_coach()
            leave.to_confirm()
            leave.to_cancel()
        self.assertEqual([xmlid.split('.')[1] for xmlid in sent], [
            'hour_leave_mail_to_coach', 'hour_leave_user_payroll_notification_mail_template',
            'hour_leave_mail_notification_cancel_to_users'])
