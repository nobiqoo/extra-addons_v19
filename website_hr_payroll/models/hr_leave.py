# -*- coding: utf-8 -*-
from odoo import fields, models, _
from odoo.addons.utilities_collection.time import days360

COACH_GROUP = 'website_hr_payroll.coach_payslip_group'


class HrLeave(models.Model):
    _name = 'hr.leave'
    _inherit = ['hr.leave', 'website.leave.mail.mixin']

    user_approval_id = fields.Many2one(
        comodel_name='res.users', string='Usuario que aprueba', readonly=True, copy=False)
    enable_button_notify = fields.Boolean(
        related='leave_type_id.enable_button_notify',
        string='Habilitar botón para notificación manual', readonly=True)
    enable_approval_flow = fields.Boolean(
        related='leave_type_id.enable_approval_flow',
        string='Habilitar flujo de aprobación', readonly=True)

    def _get_start_date_str(self):
        return self._format_short_date(self.date_start)

    def _get_end_date_str(self):
        return self._format_short_date(self.date_end)

    def _get_days_qty(self):
        return days360(self.date_start, self.date_end)

    # ------------------------------------------------------------------
    # Flujo de aprobación
    # ------------------------------------------------------------------
    def to_validated(self):
        res = super().to_validated()
        for record in self.filtered(lambda r: r.state == 'validated'):
            record.user_approval_id = self.env.user
        return res

    def to_confirm(self):
        flow_records = self.filtered(lambda r: r.leave_type_id.enable_approval_flow)
        # El mentor solo tiene permiso de lectura: confirma con sudo si todas las ausencias usan el flujo.
        if flow_records == self and self.env.user.has_group(COACH_GROUP):
            self = self.sudo()
            flow_records = flow_records.sudo()
        res = super(HrLeave, self).to_confirm()
        for record in flow_records.filtered(lambda r: r.state == 'confirm'):
            if record.company_id.payroll_users_ids or record.employee_id.work_email:
                record._send_flow_mail(
                    'website_hr_payroll.hr_leave_user_payroll_notification_mail_template',
                    _('Correo para validación enviado a usuarios de nómina y solicitante.'))
        return res

    def to_cancel(self):
        draft_by_coach = self.env.user.has_group(COACH_GROUP) and all(r.state == 'draft' for r in self)
        if draft_by_coach:
            self = self.sudo()
        flow_records = self.filtered(
            lambda r: r.leave_type_id.enable_approval_flow and r.employee_id.work_email)
        res = super(HrLeave, self).to_cancel()
        flow_records.filtered(lambda r: r.state == 'cancel')._send_flow_mail(
            'website_hr_payroll.leave_mail_notification_cancel_to_users',
            _('Correo de notificación de cancelación de la ausencia enviado al solicitante.'))
        return res

    def notify_to_coach(self):
        self.filtered(lambda r: r.state == 'draft')._send_flow_mail(
            'website_hr_payroll.leave_mail_to_coach',
            _('Correo para confirmación enviado al mentor.'))

    def send_mail_approval(self):
        for record in self.filtered(lambda r: r.company_id.payroll_users_ids):
            record._send_flow_mail(
                'website_hr_payroll.hr_leave_approval_notification_mail_template',
                _('Correos de aprobación enviados.'))
