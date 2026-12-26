# -*- coding: utf-8 -*-
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

APPROVAL_STEPS = [
    ('manager', 'Jefe directo'),
    ('finance', 'Financiera'),
    ('purchase', 'Compras y pagos'),
    ('accounting', 'Contabilidad'),
]
APPROVAL_ACTIONS = [
    ('submit', 'Enviado'),
    ('approve', 'Aprobado'),
    ('reject', 'Rechazado'),
    ('cancel', 'Cancelado'),
]
STEP_GROUPS = {
    'finance': 'safra_travel.group_travel_finance',
    'purchase': 'safra_travel.group_travel_purchase',
    'accounting': 'safra_travel.group_travel_accounting',
}
APPROVAL_ACTIVITY = 'safra_travel.mail_activity_travel_approval'


class SafraTravelApproval(models.Model):
    _name = 'safra.travel.approval'
    _description = 'Registro de aprobaciones de viajes'
    _order = 'date desc, id desc'

    travel_id = fields.Many2one(
        'safra.travel', string='Viaje', required=True, ondelete='cascade', index=True)
    res_model = fields.Char(string='Modelo', required=True)
    res_id = fields.Integer(string='ID del documento', required=True)
    document = fields.Char(string='Documento')
    step = fields.Selection(APPROVAL_STEPS, string='Paso')
    action = fields.Selection(APPROVAL_ACTIONS, string='Acción', required=True)
    user_id = fields.Many2one(
        'res.users', string='Usuario', required=True, default=lambda self: self.env.user)
    date = fields.Datetime(string='Fecha', required=True, default=fields.Datetime.now)
    comment = fields.Text(string='Comentario')


class SafraTravelApprovalMixin(models.AbstractModel):
    """Pasos de aprobación comunes a viaje, solicitud de tiquetes y, en las
    siguientes fases, anticipo y legalización."""
    _name = 'safra.travel.approval.mixin'
    _description = 'Aprobaciones de viajes'

    approval_step = fields.Selection(
        APPROVAL_STEPS, string='Pendiente de', copy=False, tracking=True, readonly=True)
    can_approve = fields.Boolean(compute='_compute_can_approve')

    def _get_travel(self):
        return self.travel_id

    @api.depends_context('uid')
    @api.depends('approval_step')
    def _compute_can_approve(self):
        for record in self:
            record.can_approve = bool(record.approval_step) and record._user_can_approve(record.approval_step)

    # ------------------------------------------------------------------ #
    # Aprobadores
    # ------------------------------------------------------------------ #
    def _approver_users(self, step):
        self.ensure_one()
        if step == 'manager':
            travel = self._get_travel()
            return (travel.manager_user_id | travel.substitute_user_id).filtered('active')
        group = self.env.ref(STEP_GROUPS[step])
        # Primero los miembros directos del grupo: Financiera hereda los demás
        # roles y no debe recibir las tareas de Compras o Contabilidad.
        return (group.user_ids or group.all_user_ids).filtered(lambda u: u.active and not u.share)

    def _user_can_approve(self, step):
        self.ensure_one()
        user = self.env.user
        if self.env.su:
            return True
        if step == 'manager':
            return user in self._approver_users(step) or user.has_group('safra_travel.group_travel_finance')
        return user.has_group(STEP_GROUPS[step])

    def _check_can_approve(self):
        for record in self:
            if not record.approval_step:
                raise UserError(self.env._('%s no tiene una aprobación pendiente.', record.display_name))
            if not record._user_can_approve(record.approval_step):
                raise AccessError(self.env._(
                    'Usted no puede aprobar %(doc)s en el paso "%(step)s".',
                    doc=record.display_name,
                    step=dict(APPROVAL_STEPS)[record.approval_step]))

    # ------------------------------------------------------------------ #
    # Trazabilidad
    # ------------------------------------------------------------------ #
    def _log_approval(self, action, step=False, comment=False):
        for record in self:
            self.env['safra.travel.approval'].sudo().create({
                'travel_id': record._get_travel().id,
                'res_model': record._name,
                'res_id': record.id,
                'document': record.display_name,
                'step': step or record.approval_step,
                'action': action,
                'comment': comment,
            })
            body = Markup('<b>%s</b>') % dict(APPROVAL_ACTIONS)[action]
            step_label = dict(APPROVAL_STEPS).get(step or record.approval_step)
            if step_label:
                body += Markup(' · %s') % step_label
            if comment:
                body += Markup('<br/>%s') % comment
            record.message_post(body=body)

    def _request_approval(self, step, summary):
        """Deja el documento pendiente del paso y asigna una actividad a cada aprobador."""
        for record in self:
            users = record._approver_users(step)
            if not users:
                raise UserError(self.env._(
                    'No hay quién apruebe "%(step)s" para %(doc)s. Revise el jefe directo del '
                    'empleado (equipo de ventas o Empleados) o los usuarios del grupo.',
                    step=dict(APPROVAL_STEPS)[step], doc=record.display_name))
            record.approval_step = step
            for user in users:
                record.sudo().activity_schedule(
                    APPROVAL_ACTIVITY, user_id=user.id, summary=summary,
                    date_deadline=fields.Date.context_today(record))

    def _close_approvals(self, feedback=None):
        activity_type = self.env.ref(APPROVAL_ACTIVITY)
        activities = self.sudo().activity_ids.filtered(lambda a: a.activity_type_id == activity_type)
        if feedback:
            # Se marca hecha la del usuario que aprobó; las de los demás aprobadores
            # (suplente, otros miembros del grupo) ya no aplican y se borran.
            mine = activities.filtered(lambda a: a.user_id == self.env.user)
            mine.action_feedback(feedback=feedback)
            activities -= mine
        activities.unlink()
        self.approval_step = False

    def _notify_users(self, users, subject, body):
        for record in self:
            partners = users.partner_id
            if partners:
                record.message_notify(
                    partner_ids=partners.ids, subject=subject, body=body,
                    email_layout_xmlid='mail.mail_notification_layout')

    # ------------------------------------------------------------------ #
    # Botones de aprobación con comentario
    # ------------------------------------------------------------------ #
    def _open_comment_wizard(self, action, title):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': title,
            'res_model': 'safra.travel.comment.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_res_model': self._name,
                'default_res_id': self.id,
                'default_action': action,
            },
        }

    def action_approve_wizard(self):
        self._check_can_approve()
        return self._open_comment_wizard('approve', self.env._('Aprobar'))

    def action_reject_wizard(self):
        self._check_can_approve()
        return self._open_comment_wizard('reject', self.env._('Rechazar y devolver al viajero'))

    def action_cancel_wizard(self):
        return self._open_comment_wizard('cancel', self.env._('Cancelar'))

    # ------------------------------------------------------------------ #
    # Recordatorios
    # ------------------------------------------------------------------ #
    @api.model
    def _business_days_between(self, date_from, date_to):
        days, current = 0, date_from
        while current < date_to:
            current += timedelta(days=1)
            if current.weekday() < 5:
                days += 1
        return days

    @api.model
    def _cron_approval_reminders(self):
        activity_type = self.env.ref(APPROVAL_ACTIVITY)
        today = fields.Date.context_today(self)
        policy = self.env['safra.travel.policy']
        activities = self.env['mail.activity'].search([
            ('activity_type_id', '=', activity_type.id),
            ('res_model', 'in', ['safra.travel', 'safra.travel.ticket.request']),
        ])
        for activity in activities:
            record = self.env[activity.res_model].browse(activity.res_id).exists()
            if not record:
                continue
            limit = (policy._get_policy(today, record.company_id).approval_reminder_days) or 2
            if self._business_days_between(activity.create_date.date(), today) <= limit:
                continue
            record._notify_users(
                activity.user_id,
                self.env._('Recordatorio: %s pendiente de su aprobación', record.display_name),
                Markup('<p>%s</p>') % self.env._(
                    '%(doc)s lleva más de %(days)s días hábiles esperando su aprobación.',
                    doc=record.display_name, days=limit))
