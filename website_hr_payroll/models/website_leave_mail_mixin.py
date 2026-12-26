# -*- coding: utf-8 -*-
from odoo import models

MONTHS = ('ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic')


class WebsiteLeaveMailMixin(models.AbstractModel):
    _name = 'website.leave.mail.mixin'
    _description = 'Correos de ausencias (por días y por horas)'

    # ------------------------------------------------------------------
    # Correos destino (usados por las plantillas de correo)
    # ------------------------------------------------------------------
    def _get_website_coach_emails(self):
        """Correo del instructor (o contacto instructor) del empleado de la ausencia."""
        self.ensure_one()
        employee = self.employee_id
        # Esta opción la define hr_payroll_co; en versiones que no la tienen se usa el instructor.
        if getattr(self.company_id, 'use_partner_like_coach', False):
            return employee.coach_partner_id.email or ''
        coach = employee.coach_id
        return coach.work_email or coach.payroll_mail_notifier or coach.partner_id.email or ''

    def _get_website_employee_emails(self):
        """Correo del empleado que registró la ausencia."""
        self.ensure_one()
        employee = self.employee_id
        return employee.payroll_mail_notifier or employee.work_email or employee.partner_id.email or ''

    def _get_payroll_users_employees(self):
        self.ensure_one()
        return self.env['hr.employee'].sudo().search(
            [('user_id', 'in', self.company_id.payroll_users_ids.ids)])

    def _get_website_payroll_emails(self):
        """Correos de los usuarios notificadores de nómina de la compañía."""
        self.ensure_one()
        emails = []
        for user in self.company_id.payroll_users_ids:
            employee = self.env['hr.employee'].sudo().search([('user_id', '=', user.id)], limit=1)
            email = employee.payroll_mail_notifier or employee.work_email or user.email
            if email and email not in emails:
                emails.append(email)
        return ','.join(emails)

    def _get_approval_request_emails(self):
        """Usuarios de nómina y solicitante: pedir la validación de la ausencia confirmada."""
        self.ensure_one()
        emails = []
        for employee in self._get_payroll_users_employees():
            if employee.work_email:
                emails.append(employee.work_email)
        if self.employee_id.work_email:
            emails.append(self.employee_id.work_email)
        return ','.join(dict.fromkeys(emails))

    def _get_approval_result_emails(self):
        """Usuarios de nómina y solicitante: resultado de la aprobación."""
        self.ensure_one()
        emails = []
        for employee in self._get_payroll_users_employees():
            if employee.payroll_mail_notifier:
                emails.append(employee.payroll_mail_notifier)
        if self.employee_id.payroll_mail_notifier:
            emails.append(self.employee_id.payroll_mail_notifier)
        return ','.join(dict.fromkeys(emails))

    def _get_refuse_emails(self):
        self.ensure_one()
        return self.employee_id.work_email or ''

    # ------------------------------------------------------------------
    # Textos usados en las plantillas
    # ------------------------------------------------------------------
    @staticmethod
    def _format_short_date(value):
        return f"{value.day} {MONTHS[value.month - 1]} {value.year}" if value else ''

    def _get_requested_date_str(self):
        return self._format_short_date(self.create_date)

    def _get_state_request(self):
        if self.state == 'validated':
            return 'APROBADO'
        if self.state == 'cancel':
            return 'RECHAZADO'
        return 'PENDIENTE'

    # ------------------------------------------------------------------
    # Envío
    # ------------------------------------------------------------------
    def _send_flow_mail(self, xmlid, log_message):
        template = self.env.ref(xmlid)
        for record in self:
            template.send_mail(record.id)
            record.message_post(body=log_message)
