# -*- coding: utf-8 -*-

from datetime import datetime
from unittest.mock import patch

from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo.tests import common, tagged


# Las sesiones de prueba son del 4 al 6 de noviembre de 2026: se fija «hoy» antes para que sean futuras
@freeze_time('2026-11-01 12:00:00')
@tagged('post_install', '-at_install')
class TestCalendarBridge(common.TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, mail_create_nolog=True, no_reset_password=True))
        cls.env['ir.config_parameter'].sudo().set_param('project_odone.calendar_bridge', True)
        cls.manager = cls.env['res.users'].create({
            'name': 'Gerente Proyecto',
            'login': 'gerente_bridge',
            'email': 'gerente@example.com',
            'tz': 'America/Bogota',
            'group_ids': [(6, 0, [cls.env.ref('project.group_project_manager').id])],
        })
        cls.consultant_user = cls.env['res.users'].create({
            'name': 'Consultora Ana',
            'login': 'ana_bridge',
            'email': 'ana@example.com',
            'tz': 'America/Bogota',
        })
        cls.other_user = cls.env['res.users'].create({
            'name': 'Consultor Luis',
            'login': 'luis_bridge',
            'email': 'luis@example.com',
            'tz': 'America/Bogota',
        })
        cls.consultant = cls.env['hr.employee'].create({
            'name': 'Consultora Ana',
            'user_id': cls.consultant_user.id,
            'tz': 'America/Bogota',
        })
        cls.other = cls.env['hr.employee'].create({
            'name': 'Consultor Luis',
            'user_id': cls.other_user.id,
            'tz': 'America/Bogota',
        })
        cls.customer = cls.env['res.partner'].create({
            'name': 'Cliente Argos',
            'street': 'Calle 10 # 20-30',
            'city': 'Medellín',
        })
        cls.project = cls.env['project.project'].create({
            'name': 'Implementación Argos',
            'partner_id': cls.customer.id,
            'user_id': cls.manager.id,
        })
        cls.phase = cls.project.phase_task_ids.filtered(lambda t: t.project_phase_id)[:1] or cls.env['project.task'].create({
            'name': 'Capacitación',
            'project_id': cls.project.id,
        })

    def _slot(self, **vals):
        values = {
            'resource_id': self.consultant.resource_id.id,
            'project_id': self.project.id,
            'task_id': self.phase.id,
            # 4 de noviembre de 2026, 8:00 a 12:00 hora Colombia
            'start_datetime': datetime(2026, 11, 4, 13, 0),
            'end_datetime': datetime(2026, 11, 4, 17, 0),
            'send_to_calendar': True,
        }
        values.update(vals)
        return self.env['planning.slot'].create(values)

    def test_bridge_disabled(self):
        """Con el interruptor apagado ni los turnos ni las visitas crean eventos."""
        self.env['ir.config_parameter'].sudo().set_param('project_odone.calendar_bridge', False)
        slot = self._slot(state='published')
        self.assertFalse(slot.calendar_event_id)
        self.assertIn('desactivado', slot.calendar_sync_warning)
        self.assertFalse(self.env['calendar.event'].search_count([('planning_slot_id', '=', slot.id)]))
        fsm_project = self.env['project.project'].create({
            'name': 'Servicio de Campo',
            'is_fsm': True,
            'company_id': self.env.company.id,
            'user_id': self.manager.id,
        })
        visit = self.env['project.task'].create({
            'name': 'Visita levantamiento',
            'project_id': fsm_project.id,
            'partner_id': self.customer.id,
            'user_ids': [(6, 0, self.consultant_user.ids)],
            'planned_date_begin': datetime(2026, 11, 4, 13, 0),
            'date_deadline': datetime(2026, 11, 4, 17, 0),
        })
        self.assertFalse(visit.calendar_event_id)

    def test_ca09_publish_creates_event(self):
        """CA-09: al publicar una sesión marcada se crea el evento con cliente, fase y modalidad."""
        slot = self._slot()
        self.assertFalse(slot.calendar_event_id, 'Un turno en borrador no genera evento')
        slot.state = 'published'
        event = slot.calendar_event_id
        self.assertTrue(event)
        phase_name = self.phase.project_phase_id.name or self.phase.name
        self.assertEqual(event.name, 'Cliente Argos · Implementación Argos · %s · Remoto' % phase_name)
        self.assertEqual(event.user_id, self.manager)
        self.assertEqual(event.partner_ids, self.consultant_user.partner_id | self.manager.partner_id)
        self.assertEqual(event.start, slot.start_datetime)
        self.assertEqual(event.stop, slot.end_datetime)
        self.assertTrue(event.guests_readonly)
        self.assertEqual(event.planning_slot_id, slot)
        self.assertEqual((event.res_model, event.res_id), ('project.task', self.phase.id))
        self.assertIn('model=project.task', event.description)
        # Remoto sin Google del organizador: enlace de videollamada de Odoo
        self.assertTrue(event.videocall_location)
        google_values = event._google_values()
        self.assertFalse(google_values['guestsCanModify'])
        self.assertIn('ana@example.com', [a['email'] for a in google_values['attendees']])

    def test_ca09_onsite_uses_customer_address(self):
        slot = self._slot(session_mode='onsite')
        slot.state = 'published'
        event = slot.calendar_event_id
        self.assertTrue(event.name.endswith('· Presencial'))
        self.assertIn('Calle 10 # 20-30', event.location)
        self.assertIn('Medellín', event.location)

    def test_remote_event_requests_google_meet(self):
        """Si el organizador tiene Google, la sesión remota no lleva ubicación y Google crea el Meet."""
        Users = type(self.env['res.users'])
        with patch.object(Users, '_planning_google_connected', lambda user: True):
            slot = self._slot()
            slot.state = 'published'
            self.assertFalse(slot.calendar_sync_warning)
        event = slot.calendar_event_id
        self.assertFalse(event.videocall_location)
        self.assertFalse(event.location)
        self.assertIn('conferenceData', event._google_values())

    def test_ca10_changes_update_same_event(self):
        """CA-10: cambiar la fecha o el consultor actualiza el mismo evento, sin duplicarlo."""
        slot = self._slot()
        slot.state = 'published'
        event = slot.calendar_event_id
        slot.write({
            'start_datetime': datetime(2026, 11, 5, 13, 0),
            'end_datetime': datetime(2026, 11, 5, 15, 0),
        })
        self.assertEqual(slot.calendar_event_id, event)
        self.assertEqual(event.start, datetime(2026, 11, 5, 13, 0))
        self.assertEqual(event.stop, datetime(2026, 11, 5, 15, 0))
        slot.resource_id = self.other.resource_id
        self.assertEqual(slot.calendar_event_id, event)
        self.assertEqual(event.partner_ids, self.other_user.partner_id | self.manager.partner_id)
        self.assertEqual(self.env['calendar.event'].search_count([('planning_slot_id', '=', slot.id)]), 1)

    def test_ca10_update_as_other_planner(self):
        """Otro usuario puede reprogramar aunque el evento solo lo modifique el organizador en Google."""
        planner = self._planner()
        slot = self._slot()
        slot.state = 'published'
        slot.with_user(planner).write({'end_datetime': datetime(2026, 11, 4, 16, 0)})
        self.assertEqual(slot.calendar_event_id.stop, datetime(2026, 11, 4, 16, 0))

    def test_unpublish_or_delete_removes_event(self):
        slot = self._slot()
        slot.state = 'published'
        event = slot.calendar_event_id
        slot.action_unpublish()
        self.assertFalse(slot.calendar_event_id)
        self.assertFalse(event.exists())
        slot.state = 'published'
        event = slot.calendar_event_id
        self.assertTrue(event)
        slot.send_to_calendar = False
        self.assertFalse(event.exists())
        slot.send_to_calendar = True
        event = slot.calendar_event_id
        slot.unlink()
        self.assertFalse(event.exists())

    def test_macro_slot_has_no_event(self):
        slot = self._slot(send_to_calendar=False, state='published')
        self.assertFalse(slot.calendar_event_id)

    def test_only_single_day_slots(self):
        with self.assertRaises(ValidationError):
            self._slot(end_datetime=datetime(2026, 11, 6, 17, 0))

    def test_ca11_decline_creates_activity(self):
        """CA-11: si el consultor rechaza, el gerente recibe una actividad de reprogramación en la tarea."""
        slot = self._slot()
        slot.state = 'published'
        event = slot.calendar_event_id
        attendee = event.attendee_ids.filtered(lambda a: a.partner_id == self.consultant_user.partner_id)
        # Lo que escribe la sincronización con Google cuando el asistente rechaza
        event.with_context(dont_notify=True).write({'attendee_ids': [(1, attendee.id, {'state': 'declined'})]})
        activity = self.phase.activity_ids.filtered(lambda a: 'Reprogramar' in (a.summary or ''))
        self.assertEqual(len(activity), 1)
        self.assertEqual(activity.user_id, self.manager)
        self.assertIn('Consultora Ana', activity.summary)
        # Un segundo rechazo del mismo asistente no duplica la actividad
        attendee.do_decline()
        self.assertEqual(len(self.phase.activity_ids.filtered(lambda a: 'Reprogramar' in (a.summary or ''))), 1)

    def test_organizer_decline_is_ignored(self):
        slot = self._slot()
        slot.state = 'published'
        event = slot.calendar_event_id
        event.attendee_ids.filtered(lambda a: a.partner_id == self.manager.partner_id).do_decline()
        self.assertFalse(self.phase.activity_ids.filtered(lambda a: 'Reprogramar' in (a.summary or '')))

    def test_google_warning(self):
        slot = self._slot()
        self.assertIn('Consultora Ana no tiene Google Calendar conectado', slot.calendar_sync_warning)
        self.assertIn('Gerente Proyecto', slot.calendar_sync_warning)

    def test_field_service_visit_creates_event(self):
        """Las visitas de Servicio de Campo generan su evento presencial, sin duplicar si tienen turno."""
        fsm_project = self.env['project.project'].create({
            'name': 'Servicio de Campo',
            'is_fsm': True,
            'company_id': self.env.company.id,
            'user_id': self.manager.id,
        })
        visit = self.env['project.task'].create({
            'name': 'Visita levantamiento',
            'project_id': fsm_project.id,
            'partner_id': self.customer.id,
            'user_ids': [(6, 0, self.consultant_user.ids)],
            'planned_date_begin': datetime(2026, 11, 4, 13, 0),
            'date_deadline': datetime(2026, 11, 4, 17, 0),
        })
        event = visit.calendar_event_id
        self.assertTrue(event)
        self.assertEqual(event.name, 'Cliente Argos · Servicio de Campo · Visita levantamiento · Presencial')
        self.assertIn('Medellín', event.location)
        self.assertEqual(event.fsm_task_id, visit)
        visit.user_ids = [(4, self.other_user.id)]
        self.assertEqual(visit.calendar_event_id, event)
        self.assertIn(self.other_user.partner_id, event.partner_ids)
        # Rechazo de la visita: actividad en la visita
        event.attendee_ids.filtered(lambda a: a.partner_id == self.other_user.partner_id).do_decline()
        self.assertTrue(visit.activity_ids.filtered(lambda a: 'Reprogramar' in (a.summary or '')))
        # Un turno de la visita enviado al calendario reemplaza el evento de la visita
        slot = self._slot(project_id=fsm_project.id, task_id=visit.id, state='published')
        self.assertTrue(slot.calendar_event_id)
        self.assertFalse(visit.calendar_event_id)
        self.assertFalse(event.exists())
        slot.unlink()
        self.assertTrue(visit.calendar_event_id)
        # Cancelar la visita elimina el evento
        event = visit.calendar_event_id
        visit.state = '1_canceled'
        self.assertFalse(visit.calendar_event_id)
        self.assertFalse(event.exists())

    def _planner(self):
        return self.env['res.users'].create({
            'name': 'Planificador',
            'login': 'planner_bridge',
            'email': 'planner@example.com',
            'group_ids': [(6, 0, [
                self.env.ref('planning.group_planning_manager').id,
                self.env.ref('project.group_project_manager').id,
            ])],
        })

    def test_archived_manager_does_not_organize(self):
        """Un gerente archivado (exempleado) no organiza ni queda invitado: organiza quien programa."""
        planner = self._planner()
        self.manager.active = False
        slot = self._slot()
        slot.with_user(planner).write({'state': 'published'})
        event = slot.calendar_event_id
        self.assertEqual(event.user_id, planner)
        self.assertEqual(event.partner_ids, self.consultant_user.partner_id | planner.partner_id)
        self.assertEqual(slot._get_calendar_organizer(), self.env.user)

    def test_past_session_has_no_event(self):
        """Ajustar una sesión que ya terminó no crea el evento: Google invitaría a una reunión pasada."""
        slot = self._slot(
            start_datetime=datetime(2026, 10, 20, 13, 0),
            end_datetime=datetime(2026, 10, 20, 17, 0),
        )
        slot.state = 'published'
        self.assertFalse(slot.calendar_event_id)
        self.assertFalse(self.env['calendar.event'].search_count([('planning_slot_id', '=', slot.id)]))
        # Un evento que ya existe sí se actualiza aunque la sesión se mueva al pasado
        slot.write({
            'start_datetime': datetime(2026, 11, 4, 13, 0),
            'end_datetime': datetime(2026, 11, 4, 17, 0),
        })
        event = slot.calendar_event_id
        self.assertTrue(event)
        slot.write({
            'start_datetime': datetime(2026, 10, 21, 13, 0),
            'end_datetime': datetime(2026, 10, 21, 17, 0),
        })
        self.assertEqual(slot.calendar_event_id, event)
        self.assertEqual(event.stop, datetime(2026, 10, 21, 17, 0))

    def test_google_skips_archived_employees(self):
        """Google no recibe el correo de un usuario interno archivado, venga de donde venga el evento;
        un cliente al que se le quitó el portal sí sigue invitado."""
        portal_user = self.env['res.users'].create({
            'name': 'Cliente con portal',
            'login': 'portal_bridge',
            'email': 'cliente@example.com',
            'group_ids': [(6, 0, [self.env.ref('base.group_portal').id])],
        })
        event = self.env['calendar.event'].create({
            'name': 'Reunión manual',
            'start': datetime(2026, 11, 4, 13, 0),
            'stop': datetime(2026, 11, 4, 14, 0),
            'user_id': self.manager.id,
            'partner_ids': [(6, 0, (
                self.manager.partner_id | self.consultant_user.partner_id | portal_user.partner_id | self.customer
            ).ids)],
        })
        self.customer.email = 'argos@example.com'
        emails = [a['email'] for a in event._google_values()['attendees']]
        self.assertIn('ana@example.com', emails)
        (self.consultant_user | portal_user).write({'active': False})
        emails = [a['email'] for a in event._google_values()['attendees']]
        self.assertNotIn('ana@example.com', emails)
        self.assertIn('gerente@example.com', emails)
        self.assertIn('cliente@example.com', emails)
        self.assertIn('argos@example.com', emails)
