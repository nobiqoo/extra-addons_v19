# -*- coding: utf-8 -*-

from odoo import models, fields, api, _
from odoo.tools import format_datetime


CALENDAR_BRIDGE_PARAM = 'project_odone.calendar_bridge'


class CalendarEvent(models.Model):
    _inherit = 'calendar.event'

    planning_slot_id = fields.Many2one(
        comodel_name='planning.slot',
        string='Turno de planificación',
        index='btree_not_null',
        ondelete='set null',
        readonly=True,
        copy=False,
    )
    fsm_task_id = fields.Many2one(
        comodel_name='project.task',
        string='Visita de Servicio de Campo',
        index='btree_not_null',
        ondelete='set null',
        readonly=True,
        copy=False,
    )

    @api.model
    def _planning_bridge_enabled(self):
        """Interruptor del puente turnos/visitas → calendario (Ajustes de Planificación, apagado por
        defecto). Apagado no se crean, actualizan ni borran eventos; los ya creados quedan como están."""
        return bool(self.env['ir.config_parameter'].sudo().get_param(CALENDAR_BRIDGE_PARAM))

    @api.model
    def _planning_bridge_values(self, name_parts, organizer, users, start, stop, onsite, partner, record):
        """Valores del evento generado desde un turno o una visita.

        Título «Cliente · Proyecto · Fase · Remoto/Presencial»; el gerente es el organizador y los
        consultores asistentes. Los invitados no pueden modificarlo desde Google. En sesiones remotas
        sin ubicación, Google crea el enlace de Meet al sincronizar.

        Los usuarios archivados (exempleados) no organizan ni asisten: su buzón ya no existe y Google
        devolvería un rebote por cada invitación. Si el gerente está archivado, organiza quien
        programa la sesión.
        """
        users = users.filtered('active')
        if not organizer.active:
            organizer = self.env.user
        base_url = record.get_base_url()
        link = '%s/web#id=%s&model=%s&view_type=form' % (base_url, record.id, record._name)
        location = False
        if onsite and partner:
            location = ', '.join(
                line.strip() for line in partner._display_address(without_company=True).split('\n') if line.strip()
            )
        return {
            'name': ' · '.join(part for part in name_parts if part),
            'user_id': organizer.id,
            'partner_ids': [fields.Command.set((users.partner_id | organizer.partner_id).ids)],
            'start': start,
            'stop': stop,
            'allday': False,
            'location': location,
            'description': '<p>%s: <a href="%s">%s</a></p>' % (
                _('Ver en Odoo'), link, record.display_name,
            ),
            'res_model_id': self.env['ir.model']._get_id(record._name),
            'res_id': record.id,
            'guests_readonly': True,
        }

    @api.model
    def _planning_bridge_upsert(self, event, values, remote=False):
        """Crea o actualiza el evento como su organizador, para respetar el permiso de modificación de Google."""
        if event:
            event.with_user(event.user_id).sudo().write(values)
            return event
        if values.get('stop') and values['stop'] <= fields.Datetime.now():
            # Sesión que ya terminó (p. ej. al ajustar tareas viejas): no se crea el evento, porque
            # Google enviaría la invitación a una reunión que ya pasó
            return self.browse()
        organizer = self.env['res.users'].browse(values['user_id'])
        event = self.with_user(organizer).sudo().create(values)
        if remote and not event.videocall_location and not organizer._planning_google_connected():
            # Sin Google no hay enlace de Meet: se usa la videollamada de Odoo
            event._set_discuss_videocall_location()
        return event.with_env(self.env)

    def _google_values(self):
        """No invita en Google a usuarios internos archivados (exempleados), venga de donde venga el
        evento: sus buzones ya no existen y cada invitación o actualización rebotaría a quien sincroniza."""
        values = super()._google_values()
        if values.get('attendees'):
            blocked = self._get_archived_employee_emails()
            if blocked:
                values['attendees'] = [att for att in values['attendees'] if att['email'] not in blocked]
        return values

    def _get_archived_employee_emails(self):
        """Correos de los asistentes cuyos usuarios internos están todos archivados.

        Solo usuarios internos: al quitar el acceso al portal Odoo archiva el usuario del cliente, y ese
        contacto debe seguir recibiendo invitaciones.
        """
        partners = self.attendee_ids.partner_id
        if not partners:
            return set()
        users = self.env['res.users'].sudo().with_context(active_test=False).search([
            ('partner_id', 'in', partners.ids),
            ('share', '=', False),
        ])
        archived = users.filtered(lambda u: not u.active).partner_id - users.filtered('active').partner_id
        return set(archived.sudo().mapped('email_normalized')) - {False}

    @api.model
    def _planning_bridge_remove(self, events):
        for event in events.exists():
            event.with_user(event.user_id).sudo().unlink()

    def _planning_bridge_notify_decline(self, attendee):
        """Actividad de reprogramación al gerente cuando un consultor rechaza la sesión."""
        self.ensure_one()
        if not (self.planning_slot_id or self.fsm_task_id) or attendee.partner_id == self.user_id.partner_id:
            return
        record = self.fsm_task_id or self.planning_slot_id.task_id or self.planning_slot_id.project_id
        if not record:
            return
        record.sudo().activity_schedule(
            'mail.mail_activity_data_todo',
            user_id=self.user_id.id,
            summary=_('Reprogramar: %s rechazó la sesión') % attendee.partner_id.name,
            note=_('%(partner)s rechazó «%(event)s» del %(date)s.') % {
                'partner': attendee.partner_id.name,
                'event': self.name,
                'date': format_datetime(self.env, self.start, tz=self.user_id.tz, dt_format='short'),
            },
        )


class CalendarAttendee(models.Model):
    _inherit = 'calendar.attendee'

    def write(self, vals):
        declined = self.filtered(lambda a: a.state != 'declined') if vals.get('state') == 'declined' else self.browse()
        res = super().write(vals)
        for attendee in declined:
            attendee.event_id._planning_bridge_notify_decline(attendee)
        return res


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _planning_google_connected(self):
        self.ensure_one()
        user = self.sudo()
        return bool(user.google_calendar_rtoken) and not user.google_synchronization_stopped
