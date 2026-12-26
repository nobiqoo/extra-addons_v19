# -*- coding: utf-8 -*-

from collections import defaultdict
from datetime import datetime, time, timedelta

import pytz

from odoo import models, fields
from odoo.tools.date_utils import sum_intervals
from odoo.tools.intervals import Intervals

# Ausencias de nómina que ya están en firme
LEAVE_APPROVED_STATES = ('validated', 'paid')

SENIORITY_SELECTION = [
    ('1', 'Junior'),
    ('2', 'Semi-senior'),
    ('3', 'Senior'),
]


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    process_id = fields.Many2one(
        comodel_name='project.process',
        string='Especialidad principal',
    )
    secondary_process_ids = fields.Many2many(
        comodel_name='project.process',
        relation='hr_employee_secondary_process_rel',
        column1='employee_id',
        column2='process_id',
        string='Especialidades secundarias',
    )
    seniority = fields.Selection(
        selection=SENIORITY_SELECTION,
        string='Seniority',
    )

    def _get_planning_period_utc(self, date_from, date_to):
        """Rango [date_from 00:00, date_to + 1 día 00:00) en la zona horaria del empleado, en UTC."""
        self.ensure_one()
        tz = pytz.timezone(self.tz or 'UTC')
        start = tz.localize(datetime.combine(date_from, time.min)).astimezone(pytz.utc)
        end = tz.localize(datetime.combine(date_to + timedelta(days=1), time.min)).astimezone(pytz.utc)
        return start, end

    def _get_planning_work_hours(self, date_from, date_to):
        """Horas laborables del horario del empleado en el rango, sin ausencias ni festivos."""
        self.ensure_one()
        if date_from > date_to:
            return 0.0
        start, end = self._get_planning_period_utc(date_from, date_to)
        work_intervals, _calendar_intervals = self.sudo().resource_id._get_valid_work_intervals(start, end)
        return sum_intervals(work_intervals[self.resource_id.id])

    def _get_planning_weekly_hours(self):
        """Horas por semana del horario laboral del empleado (sin almuerzo)."""
        self.ensure_one()
        calendar = self.resource_calendar_id or self.company_id.resource_calendar_id
        if not calendar:
            return 0.0
        attendances = calendar.attendance_ids.filtered(
            lambda a: a.day_period != 'lunch' and a.display_type != 'line_section'
        )
        hours = sum(attendance.hour_to - attendance.hour_from for attendance in attendances)
        return hours / 2 if calendar.two_weeks_calendar else hours

    def _get_planning_capacity(self, date_from, date_to, exclude_slots=None):
        """Capacidad y ocupación de cada empleado entre date_from y date_to (ambos inclusive).

        - Capacidad: horas del horario laboral menos ausencias aprobadas y festivos.
        - Horas ocupadas: turnos de Planning y tareas de Servicio de Campo del empleado;
          si cruzan el borde del rango se prorratean según el horario laboral.

        :return: {employee_id: {'capacity', 'occupied', 'free', 'utilization'}}
        """
        exclude_ids = [slot_id for slot_id in (exclude_slots or self.env['planning.slot']).ids if isinstance(slot_id, int)]
        result = {}
        for employee in self.sudo():
            resource = employee.resource_id
            start, end = employee._get_planning_period_utc(date_from, date_to)
            # Odoo 19: recurso flexible (horario flexible o sin horario) usa intervalos y topes propios
            hours_per_day, hours_per_week = {}, {}
            if resource._is_flexible():
                work_intervals, hours_per_day, hours_per_week = resource._get_flexible_resource_valid_work_intervals(start, end)
                calendar_intervals = {}
            else:
                work_intervals, calendar_intervals = resource._get_valid_work_intervals(start, end)
            capacity = sum_intervals(work_intervals[resource.id])
            slots = self.env['planning.slot'].sudo().search([
                ('resource_id', '=', resource.id),
                ('start_datetime', '<', end.replace(tzinfo=None)),
                ('end_datetime', '>', start.replace(tzinfo=None)),
                ('id', 'not in', exclude_ids),
            ])
            occupied = sum(
                slot._get_duration_over_period(start, end, work_intervals, calendar_intervals, hours_per_day, hours_per_week)
                for slot in slots
            )
            occupied += employee._get_planning_fsm_hours(start, end, work_intervals[resource.id], slots)
            result[employee.id] = {
                'capacity': capacity,
                'occupied': occupied,
                'free': capacity - occupied,
                'utilization': self._get_planning_utilization(occupied, capacity),
            }
        return result

    def _get_planning_fsm_hours(self, start, end, work_intervals, slots):
        """Horas de las tareas de Servicio de Campo del empleado dentro del rango.

        Cuenta las horas asignadas de la tarea (o su duración en horario laboral si no tiene),
        prorrateadas por la parte de la tarea que cae en el rango. Las tareas que ya tienen
        un turno del empleado no se cuentan dos veces.
        """
        self.ensure_one()
        if not self.user_id:
            return 0.0
        tasks = self.env['project.task'].sudo().search([
            ('is_fsm', '=', True),
            ('user_ids', 'in', self.user_id.ids),
            ('state', '!=', '1_canceled'),
            ('planned_date_begin', '<', end.replace(tzinfo=None)),
            ('date_deadline', '>', start.replace(tzinfo=None)),
            ('id', 'not in', slots.task_id.ids),
        ])
        hours = 0.0
        for task in tasks:
            task_start = pytz.utc.localize(task.planned_date_begin)
            task_end = pytz.utc.localize(task.date_deadline)
            in_range = sum_intervals(Intervals([(
                max(task_start, start), min(task_end, end), self.env['resource.calendar.attendance']
            )]) & work_intervals)
            inside = task_start >= start and task_end <= end
            if inside:
                total = in_range
            else:
                task_intervals, _calendar_intervals = self.resource_id._get_valid_work_intervals(task_start, task_end)
                total = sum_intervals(task_intervals[self.resource_id.id])
            if total:
                hours += (task.allocated_hours or total) * in_range / total
            elif inside:
                # Visita fuera del horario laboral: cuenta completa
                hours += task.allocated_hours
        return hours

    def _get_payroll_days_off(self, date_from, date_to):
        """Festivos y ausencias aprobadas de la nómina colombiana, si está instalada: no pasan por el
        horario laboral. No es dependencia del módulo; sin ella solo cuenta el horario de Odoo.

        :return: ([fechas festivas], {employee_id: [(fecha inicial, fecha final)]})
        """
        holidays, leaves_by_employee = [], defaultdict(list)
        if 'hr.day.off' in self.env:
            holidays = self.env['hr.day.off'].sudo().search([
                ('date', '>=', date_from), ('date', '<=', date_to),
            ]).mapped('date')
        if 'hr.leave' in self.env and 'leave_type_id' in self.env['hr.leave']._fields:
            for leave in self.env['hr.leave'].sudo().search([
                ('employee_id', 'in', self.ids),
                ('state', 'in', LEAVE_APPROVED_STATES),
                ('date_start', '<=', date_to),
                ('date_end', '>=', date_from),
                # Vacaciones pagadas en dinero: la persona sigue trabajando
                ('leave_type_id.category_type', '!=', 'VAC_MONEY'),
            ]):
                leaves_by_employee[leave.employee_id.id].append((leave.date_start, leave.date_end))
        return holidays, leaves_by_employee

    def _get_main_planning_role(self):
        """Rol predeterminado de la persona o, si no tiene, el primero de sus roles."""
        self.ensure_one()
        return (self.resource_id.default_role_id | self.resource_id.role_ids)[:1]

    def _get_occupancy(self, date_from, date_to):
        """Ocupación de cada empleado según sus tareas de Servicio de Campo (fechas inclusive).

        - Horas laborables: horario del empleado menos festivos (calendario de nómina) y ausencias
          aprobadas.
        - Cada tarea ocupa completo a cada persona asignada, por su duración planeada dentro del
          horario laborable.
        - Horas ocupadas: cada hora del calendario cuenta una sola vez, aunque se crucen tareas.
          Total asignado: la suma de todas las tareas. La diferencia son las horas cruzadas.
        - Las tareas con una etiqueta que no ocupa al rol principal de la persona no cuentan; se
          devuelven aparte.

        :return: {employee_id: {'work_hours', 'holiday_hours', 'absence_hours', 'occupied_hours',
            'assigned_hours', 'overlap_hours', 'free_days': [date], 'partial_days': [(date, horas)],
            'tasks': [{'task', 'hours', 'overlap_hours', 'overlap_tasks'}],
            'ignored_tasks': [{'task', 'hours'}]}}
        """
        employees = self.sudo()
        attendance = self.env['resource.calendar.attendance']
        holidays, leaves_by_employee = employees._get_payroll_days_off(date_from, date_to)
        periods = {employee.id: employee._get_planning_period_utc(date_from, date_to) for employee in employees}
        tasks_by_user = defaultdict(lambda: self.env['project.task'].sudo())
        if employees.user_id:
            # Mismo alcance que «Planificación por usuario»
            for task in self.env['project.task'].sudo().search([
                ('is_fsm', '=', True),
                ('project_id', '!=', False),
                ('display_in_project', '=', True),
                ('user_ids', 'in', employees.user_id.ids),
                ('state', '!=', '1_canceled'),
                ('planned_date_begin', '<', max(end for _start, end in periods.values()).replace(tzinfo=None)),
                ('date_deadline', '>', min(start for start, _end in periods.values()).replace(tzinfo=None)),
            ], order='planned_date_begin, id'):
                for user in task.user_ids:
                    tasks_by_user[user.id] |= task

        result = {}
        for employee in employees:
            tz = pytz.timezone(employee.tz or 'UTC')
            start, end = periods[employee.id]
            resource = employee.resource_id

            def days_interval(first, last):
                return (
                    tz.localize(datetime.combine(first, time.min)),
                    tz.localize(datetime.combine(last + timedelta(days=1), time.min)),
                    attendance,
                )

            calendar = employee.resource_calendar_id or employee.company_id.resource_calendar_id
            schedule = calendar._attendance_intervals_batch(start, end, resources=resource)[resource.id] \
                if calendar else Intervals()
            holiday_intervals = Intervals([days_interval(day, day) for day in holidays])
            leave_intervals = Intervals([days_interval(*dates) for dates in leaves_by_employee[employee.id]])
            work_intervals = (
                resource._get_valid_work_intervals(start, end)[0][resource.id] - holiday_intervals - leave_intervals
            )
            schedule_hours = sum_intervals(schedule)
            work_hours = sum_intervals(work_intervals)
            holiday_hours = sum_intervals(schedule & holiday_intervals)

            ignored_tags = employee._get_main_planning_role().occupancy_ignored_tag_ids
            pieces, ignored_tasks = [], []
            for task in tasks_by_user[employee.user_id.id]:
                task_start = max(pytz.utc.localize(task.planned_date_begin), start)
                task_end = min(pytz.utc.localize(task.date_deadline), end)
                if task_start >= task_end:
                    continue
                intervals = Intervals([(task_start, task_end, attendance)]) & work_intervals
                if task.tag_ids & ignored_tags:
                    ignored_tasks.append({'task': task, 'hours': sum_intervals(intervals)})
                else:
                    pieces.append((task, intervals))
            tasks = []
            for task, intervals in pieces:
                crossed = [
                    (other, shared) for other, other_intervals in pieces
                    if other != task and (shared := intervals & other_intervals)
                ]
                tasks.append({
                    'task': task,
                    'hours': sum_intervals(intervals),
                    'overlap_hours': sum_intervals(Intervals([i for _other, shared in crossed for i in shared])),
                    'overlap_tasks': self.env['project.task'].union(*(other for other, _shared in crossed)),
                })
            busy = Intervals([interval for _task, intervals in pieces for interval in intervals])
            occupied_hours = sum_intervals(busy)
            assigned_hours = sum(values['hours'] for values in tasks)

            free_by_day, work_by_day = defaultdict(float), defaultdict(float)
            for intervals, by_day in ((work_intervals, work_by_day), (work_intervals - busy, free_by_day)):
                for begin, stop, _records in intervals:
                    by_day[begin.astimezone(tz).date()] += (stop - begin).total_seconds() / 3600
            free_days = [day for day in sorted(work_by_day) if work_by_day[day] - free_by_day[day] < 0.01]
            result[employee.id] = {
                'work_hours': work_hours,
                'holiday_hours': holiday_hours,
                'absence_hours': max(schedule_hours - holiday_hours - work_hours, 0.0),
                'occupied_hours': occupied_hours,
                'assigned_hours': assigned_hours,
                'overlap_hours': assigned_hours - occupied_hours,
                'free_days': free_days,
                'partial_days': [
                    (day, hours) for day, hours in sorted(free_by_day.items())
                    if hours >= 0.01 and day not in free_days
                ],
                'tasks': tasks,
                'ignored_tasks': ignored_tasks,
            }
        return result

    def _get_planning_weekly_overloads(self, date_from, date_to, allocated_percentage, exclude_slots=None):
        """Semanas (lunes a domingo) en las que el empleado supera el umbral de sobrecarga
        si se le asigna el % de dedicación indicado entre date_from y date_to."""
        threshold = self.env.company.planning_overload_threshold
        overloads = []
        week_start = date_from - timedelta(days=date_from.weekday())
        while week_start <= date_to:
            week_end = week_start + timedelta(days=6)
            capacity_data = self._get_planning_capacity(week_start, week_end, exclude_slots)
            for employee in self:
                values = capacity_data[employee.id]
                new_hours = employee._get_planning_work_hours(
                    max(week_start, date_from), min(week_end, date_to)
                ) * allocated_percentage / 100.0
                utilization = self._get_planning_utilization(values['occupied'] + new_hours, values['capacity'])
                if utilization > threshold:
                    overloads.append({
                        'employee_id': employee.id,
                        'week_start': week_start,
                        'capacity': values['capacity'],
                        'occupied': values['occupied'],
                        'new_hours': new_hours,
                        'utilization': utilization,
                    })
            week_start += timedelta(days=7)
        return overloads

    def _get_planning_utilization(self, occupied, capacity):
        if capacity:
            return occupied / capacity * 100.0
        return 100.0 if occupied > 0 else 0.0
