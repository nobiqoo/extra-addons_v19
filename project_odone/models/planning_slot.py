# -*- coding: utf-8 -*-

from datetime import timedelta

import pytz

from odoo import models, fields, api, _
from odoo.exceptions import ValidationError

SESSION_MODE_SELECTION = [
    ('remote', 'Remoto'),
    ('onsite', 'Presencial'),
]

CALENDAR_SYNC_FIELDS = {
    'send_to_calendar', 'session_mode', 'state', 'start_datetime', 'end_datetime',
    'resource_id', 'project_id', 'task_id', 'name',
}

ASSIGNMENT_STATE_SELECTION = [
    ('planned', 'Planificada'),
    ('active', 'Activa'),
    ('finished', 'Finalizada'),
]


class PlanningSlot(models.Model):
    _inherit = 'planning.slot'

    task_id = fields.Many2one(
        comodel_name='project.task',
        string='Tarea / fase',
        domain="[('project_id', '=?', project_id)]",
        index='btree_not_null',
        ondelete='set null',
    )
    overload_warning = fields.Char(
        string='Advertencia de sobrecarga',
        compute='_compute_overload_warning',
    )
    send_to_calendar = fields.Boolean(
        string='Enviar a calendario',
        help='Al publicar el turno se crea un evento en el calendario del consultor, '
             'que se sincroniza con su Google Calendar.',
    )
    session_mode = fields.Selection(
        selection=SESSION_MODE_SELECTION,
        string='Modalidad',
        default='remote',
    )
    calendar_event_id = fields.Many2one(
        comodel_name='calendar.event',
        string='Evento de calendario',
        readonly=True,
        copy=False,
        ondelete='set null',
    )
    calendar_sync_warning = fields.Char(
        string='Advertencia de calendario',
        compute='_compute_calendar_sync_warning',
    )
    assignment_state = fields.Selection(
        selection=ASSIGNMENT_STATE_SELECTION,
        string='Estado de la asignación',
        compute='_compute_assignment_state',
        store=True,
        help='Fase completada: Finalizada; fase en curso o retrasada: Activa; resto: Planificada. '
             'Sin fase, según las fechas del turno.',
    )
    reschedule_count = fields.Integer(
        string='Reprogramaciones',
        copy=False,
        readonly=True,
        help='Veces que se movió la sesión después de enviarla al calendario.',
    )

    @api.depends('task_id.phase_state', 'task_id.is_phase', 'start_datetime', 'end_datetime')
    def _compute_assignment_state(self):
        now = fields.Datetime.now()
        for slot in self:
            phase_state = slot.task_id.phase_state if slot.task_id.is_phase else False
            if phase_state in ('done', 'canceled'):
                slot.assignment_state = 'finished'
            elif phase_state in ('in_progress', 'delayed'):
                slot.assignment_state = 'active'
            elif phase_state:
                slot.assignment_state = 'planned'
            elif slot.end_datetime and slot.end_datetime < now:
                slot.assignment_state = 'finished'
            elif slot.start_datetime and slot.start_datetime <= now:
                slot.assignment_state = 'active'
            else:
                slot.assignment_state = 'planned'

    @api.model
    def _cron_update_assignment_state(self):
        """Los turnos sin fase cambian de estado con la fecha: se recalculan a diario."""
        slots = self.search([('assignment_state', '!=', 'finished')])
        self.env.add_to_compute(self._fields['assignment_state'], slots)
        slots.flush_recordset(['assignment_state'])

    @api.model_create_multi
    def create(self, vals_list):
        slots = super().create(vals_list)
        slots.filtered(lambda s: s.send_to_calendar)._sync_calendar_event()
        return slots

    def write(self, vals):
        res = super().write(vals)
        if CALENDAR_SYNC_FIELDS & set(vals):
            self.filtered(lambda s: s.send_to_calendar or s.calendar_event_id)._sync_calendar_event()
        return res

    def unlink(self):
        events = self.calendar_event_id
        fsm_tasks = self.task_id.filtered('is_fsm')
        res = super().unlink()
        self.env['calendar.event']._planning_bridge_remove(events)
        fsm_tasks.exists()._sync_calendar_event()
        return res

    @api.constrains('send_to_calendar', 'start_datetime', 'end_datetime')
    def _check_calendar_single_day(self):
        for slot in self.filtered(lambda s: s.send_to_calendar and s.start_datetime and s.end_datetime):
            tz = pytz.timezone(slot.employee_id.tz or self.env.user.tz or 'UTC')
            start = pytz.utc.localize(slot.start_datetime).astimezone(tz)
            end = pytz.utc.localize(slot.end_datetime - timedelta(seconds=1)).astimezone(tz)
            if start.date() != end.date():
                raise ValidationError(_(
                    'Solo los turnos de un día se pueden enviar al calendario. '
                    'Para sesiones de varios días use la repetición del turno.'
                ))

    @api.depends('send_to_calendar', 'resource_id', 'project_id', 'task_id')
    def _compute_calendar_sync_warning(self):
        bridge_enabled = self.env['calendar.event']._planning_bridge_enabled()
        for slot in self:
            if slot.send_to_calendar and not bridge_enabled:
                slot.calendar_sync_warning = _(
                    'El envío al calendario está desactivado en Ajustes de Planificación: no se creará el evento.'
                )
                continue
            messages = []
            if slot.send_to_calendar:
                if not slot.user_id:
                    messages.append(_('El recurso no tiene usuario: no se creará el evento de calendario.'))
                elif not slot.user_id._planning_google_connected():
                    messages.append(_(
                        '%s no tiene Google Calendar conectado: la sesión quedará solo en su calendario de Odoo.'
                    ) % slot.user_id.name)
                organizer = slot._get_calendar_organizer()
                if not organizer._planning_google_connected():
                    messages.append(_(
                        'El organizador %s no tiene Google Calendar conectado: el evento llegará a Google '
                        'en la siguiente sincronización del consultor.'
                    ) % organizer.name)
            slot.calendar_sync_warning = ' '.join(messages) or False

    def _get_calendar_organizer(self):
        self.ensure_one()
        project = self.task_id.project_id or self.project_id
        # Un gerente archivado (exempleado) no organiza: lo hace quien programa la sesión
        return project.user_id.filtered('active') or self.env.user

    def _should_have_calendar_event(self):
        self.ensure_one()
        return bool(
            self.send_to_calendar and self.state == 'published' and self.user_id
            and self.start_datetime and self.end_datetime
        )

    def _prepare_calendar_event_values(self):
        self.ensure_one()
        project = self.task_id.project_id or self.project_id
        partner = self.task_id.partner_id or project.partner_id
        values = self.env['calendar.event']._planning_bridge_values(
            name_parts=[
                partner.name,
                project.name,
                self.task_id.project_phase_id.name or self.task_id.name,
                dict(SESSION_MODE_SELECTION)[self.session_mode or 'remote'],
            ],
            organizer=self._get_calendar_organizer(),
            users=self.user_id,
            start=self.start_datetime,
            stop=self.end_datetime,
            onsite=self.session_mode == 'onsite',
            partner=partner,
            record=self.task_id or project or self,
        )
        values['planning_slot_id'] = self.id
        return values

    def _sync_calendar_event(self):
        """Mantiene un único evento por turno: lo crea al publicar, lo actualiza con cada cambio
        y lo borra al despublicar, desmarcar o cancelar el turno."""
        Event = self.env['calendar.event']
        if not Event._planning_bridge_enabled():
            return
        for slot in self:
            event = slot.calendar_event_id
            if slot._should_have_calendar_event():
                if event and (event.start, event.stop) != (slot.start_datetime, slot.end_datetime):
                    slot.reschedule_count += 1
                event = Event._planning_bridge_upsert(
                    event, slot._prepare_calendar_event_values(), remote=slot.session_mode != 'onsite',
                )
                if slot.calendar_event_id != event:
                    slot.calendar_event_id = event
            elif event:
                slot.calendar_event_id = False
                Event._planning_bridge_remove(event)
        # Una visita con turno enviado al calendario no genera un segundo evento
        self.task_id.filtered('is_fsm')._sync_calendar_event()

    @api.onchange('task_id')
    def _onchange_task_id(self):
        if self.task_id:
            self.project_id = self.task_id.project_id

    @api.depends('employee_id', 'start_datetime', 'end_datetime', 'allocated_percentage')
    def _compute_overload_warning(self):
        for slot in self:
            slot.overload_warning = False
            if not slot.employee_id or not slot.start_datetime or not slot.end_datetime:
                continue
            tz = pytz.timezone(slot.employee_id.tz or 'UTC')
            date_from = pytz.utc.localize(slot.start_datetime).astimezone(tz).date()
            date_to = pytz.utc.localize(slot.end_datetime).astimezone(tz).date()
            overloads = slot.employee_id._get_planning_weekly_overloads(
                date_from, date_to, slot.allocated_percentage, exclude_slots=slot._origin,
            )
            if overloads:
                worst = max(overloads, key=lambda o: o['utilization'])
                slot.overload_warning = (
                    '%s quedaría con %.1f %% de utilización la semana del %s '
                    '(%.1f h ocupadas + %.1f h de este turno sobre %.1f h de capacidad).'
                ) % (
                    slot.employee_id.name, worst['utilization'],
                    worst['week_start'].strftime('%d/%m/%Y'),
                    worst['occupied'], worst['new_hours'], worst['capacity'],
                )


class PlanningRole(models.Model):
    _inherit = 'planning.role'

    process_id = fields.Many2one(
        comodel_name='project.process',
        string='Especialidad',
        help='Los turnos abiertos de este rol cuentan como demanda de la especialidad.',
    )
    occupancy_ignored_tag_ids = fields.Many2many(
        comodel_name='project.tags',
        relation='planning_role_occupancy_ignored_tag_rel',
        column1='role_id',
        column2='tag_id',
        string='Etiquetas que no ocupan',
        help='Las tareas con alguna de estas etiquetas no cuentan en el informe de ocupación de las personas '
             'de este rol: ni horas, ni cruces. Si la persona tiene varios roles, manda su rol principal.',
    )
