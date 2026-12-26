# -*- coding: utf-8 -*-
import logging

from odoo import fields, models, _
from .hr_leave import COACH_GROUP

_logger = logging.getLogger(__name__)


class HrHourLeave(models.Model):
    _name = 'hr.hour.leave'
    _inherit = ['hr.hour.leave', 'website.leave.mail.mixin']

    user_approval_id = fields.Many2one(
        comodel_name='res.users', string='Usuario que aprueba', readonly=True, copy=False)
    enable_button_notify = fields.Boolean(
        related='hour_leave_type_id.enable_button_notify',
        string='Habilitar botón para notificación manual')
    enable_approval_flow = fields.Boolean(
        related='hour_leave_type_id.enable_approval_flow',
        string='Habilitar flujo de aprobación')

    # ------------------------------------------------------------------
    # Textos usados en las plantillas
    # ------------------------------------------------------------------
    def _get_leave_date_str(self):
        return self._format_short_date(self.date_start)

    def _get_schedule_str(self):
        def to_str(value):
            minutes = round(value * 60)
            return '%02d:%02d' % divmod(minutes, 60)
        return f'{to_str(self.time_start)} - {to_str(self.time_end)}'

    # ------------------------------------------------------------------
    # Registro desde el sitio web
    # ------------------------------------------------------------------
    def _notify_website_creation(self):
        """Envía las notificaciones configuradas en la compañía y las registra en el historial.

        Usa la misma configuración de las ausencias por días. Un fallo en el envío no debe
        impedir el registro de la ausencia.
        """
        self.ensure_one()
        company = self.company_id
        notifications = (
            (company.leave_notifier_website, 'website_hr_payroll.hour_leave_mail_to_coach',
             self._get_website_coach_emails(), 'instructor'),
            (company.leave_notifier_website_employee, 'website_hr_payroll.hour_leave_mail_to_employee',
             self._get_website_employee_emails(), 'empleado'),
            (company.leave_notifier_payroll_users_website, 'website_hr_payroll.hour_leave_mail_to_payroll_users',
             self._get_website_payroll_emails(), 'usuarios de nómina'),
        )
        for enabled, template_xmlid, emails, recipient in notifications:
            if not enabled:
                continue
            if not emails:
                self.message_post(body=_('No se notificó a %s: no tiene correo configurado.', recipient))
                continue
            try:
                with self.env.cr.savepoint():
                    self.env.ref(template_xmlid).send_mail(self.id, force_send=True, raise_exception=True)
            except Exception:
                _logger.exception(
                    'No se pudo enviar la notificación %s de la ausencia por horas %s', template_xmlid, self.id)
                self.message_post(body=_('No se pudo enviar el correo de notificación a %s.', recipient))
            else:
                self.message_post(
                    body=_('Correo de notificación enviado a %(recipient)s: %(emails)s',
                           recipient=recipient, emails=emails))

    # ------------------------------------------------------------------
    # Flujo de aprobación
    # ------------------------------------------------------------------
    def to_validated(self):
        res = super().to_validated()
        for record in self.filtered(lambda r: r.state == 'validated'):
            record.user_approval_id = self.env.user
        return res

    def to_confirm(self):
        flow_records = self.filtered(lambda r: r.hour_leave_type_id.enable_approval_flow)
        # El mentor solo tiene permiso de lectura: confirma con sudo si todas las ausencias usan el flujo.
        if flow_records == self and self.env.user.has_group(COACH_GROUP):
            self = self.sudo()
            flow_records = flow_records.sudo()
        res = super(HrHourLeave, self).to_confirm()
        for record in flow_records.filtered(lambda r: r.state == 'confirm'):
            if record.company_id.payroll_users_ids or record.employee_id.work_email:
                record._send_flow_mail(
                    'website_hr_payroll.hour_leave_user_payroll_notification_mail_template',
                    _('Correo para validación enviado a usuarios de nómina y solicitante.'))
        return res

    def to_cancel(self):
        draft_by_coach = self.env.user.has_group(COACH_GROUP) and all(r.state == 'draft' for r in self)
        if draft_by_coach:
            self = self.sudo()
        flow_records = self.filtered(
            lambda r: r.hour_leave_type_id.enable_approval_flow and r.employee_id.work_email)
        res = super(HrHourLeave, self).to_cancel()
        flow_records.filtered(lambda r: r.state == 'cancel')._send_flow_mail(
            'website_hr_payroll.hour_leave_mail_notification_cancel_to_users',
            _('Correo de notificación de cancelación de la ausencia por horas enviado al solicitante.'))
        return res

    def notify_to_coach(self):
        self.filtered(lambda r: r.state == 'draft')._send_flow_mail(
            'website_hr_payroll.hour_leave_mail_to_coach',
            _('Correo para confirmación enviado al mentor.'))

    def send_mail_approval(self):
        for record in self.filtered(lambda r: r.company_id.payroll_users_ids):
            record._send_flow_mail(
                'website_hr_payroll.hour_leave_approval_notification_mail_template',
                _('Correos de aprobación enviados.'))
