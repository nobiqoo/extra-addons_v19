# -*- coding: utf-8 -*-

from datetime import datetime, time, timedelta

import pytz

from odoo import models, fields, api, _
from odoo.tools import format_date

from .hr_employee import SENIORITY_SELECTION

LOAD_STATUS_SELECTION = [
    ('overloaded', 'Sobrecarga'),
    ('busy', 'Ocupado'),
    ('balanced', 'Balanceado'),
    ('available', 'Disponible'),
]

WEEKS_BACK = 4
WEEKS_AHEAD = 12


class ProjectCapacityWeek(models.Model):
    _name = 'project.capacity.week'
    _description = 'Capacidad semanal por consultor'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'week_start desc, employee_id'

    employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Consultor',
        required=True,
        index=True,
        ondelete='cascade',
    )
    user_id = fields.Many2one(
        comodel_name='res.users',
        string='Usuario',
        index=True,
    )
    manager_user_id = fields.Many2one(
        comodel_name='res.users',
        string='Jefe directo',
    )
    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Compañía',
        required=True,
    )
    week_start = fields.Date(
        string='Semana',
        required=True,
        index=True,
    )
    week_end = fields.Date(
        string='Fin de semana',
        required=True,
    )
    process_id = fields.Many2one(
        comodel_name='project.process',
        string='Especialidad principal',
    )
    seniority = fields.Selection(
        selection=SENIORITY_SELECTION,
        string='Seniority',
    )
    department_id = fields.Many2one(
        comodel_name='hr.department',
        string='Departamento',
    )
    capacity = fields.Float(
        string='Capacidad bruta (h)',
        help='Horas del horario laboral en la semana.',
    )
    absence_hours = fields.Float(
        string='Ausencias y festivos (h)',
    )
    support_reserve_hours = fields.Float(
        string='Reserva para soporte (h)',
    )
    net_capacity = fields.Float(
        string='Capacidad neta (h)',
        help='Horario laboral menos ausencias aprobadas, festivos y la reserva para soporte.',
    )
    planned_hours = fields.Float(
        string='Horas planificadas',
        help='Turnos de Planning y visitas de Servicio de Campo de la semana.',
    )
    registered_hours = fields.Float(
        string='Horas registradas',
    )
    free_hours = fields.Float(
        string='Horas libres',
    )
    billable_hours = fields.Float(
        string='Horas facturables',
    )
    support_hours = fields.Float(
        string='Horas de soporte',
    )
    unplanned_hours = fields.Float(
        string='Horas no planificadas',
        help='Horas registradas en proyectos donde el consultor no tenía turno esa semana.',
    )
    plan_compliance_rate = fields.Float(
        string='% cumplimiento del plan',
        aggregator='avg',
        help='Horas registradas en los proyectos planificados ÷ horas planificadas de la semana.',
    )
    billability_rate = fields.Float(
        string='% facturabilidad',
        aggregator='avg',
        help='Horas facturables ÷ capacidad neta.',
    )
    unplanned_rate = fields.Float(
        string='% carga no planificada',
        aggregator='avg',
        help='Horas no planificadas ÷ horas registradas.',
    )
    allocation_rate = fields.Float(
        string='% asignación',
        aggregator='avg',
        help='Horas planificadas ÷ capacidad neta.',
    )
    utilization_rate = fields.Float(
        string='% utilización real',
        aggregator='avg',
        help='Horas registradas ÷ capacidad neta.',
    )
    load_status = fields.Selection(
        selection=LOAD_STATUS_SELECTION,
        string='Semáforo',
    )
    project_count = fields.Integer(
        string='Proyectos simultáneos',
        aggregator='max',
    )
    registration_ok = fields.Boolean(
        string='Registro de horas al día',
    )

    _employee_week_uniq = models.Constraint(
        'UNIQUE (employee_id, week_start)',
        'Ya existe la semana para este consultor.',
    )

    @api.depends('employee_id', 'week_start')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s · %s' % (
                record.employee_id.name or '',
                format_date(self.env, record.week_start) if record.week_start else '',
            )

    @api.model
    def _get_status(self, rate):
        if rate > 100:
            return 'overloaded'
        if rate >= 80:
            return 'busy'
        if rate >= 40:
            return 'balanced'
        return 'available'

    @api.model
    def _get_consultants(self):
        return self.env['hr.employee'].sudo().search([
            '|', ('process_id', '!=', False), ('secondary_process_ids', '!=', False),
        ])

    @api.model
    def _get_week_start(self, day):
        return day - timedelta(days=day.weekday())

    @api.model
    def _get_worked_timesheet_domain(self):
        """Horas trabajadas: excluye las que Odoo registra solo por ausencias y festivos,
        que ya se descuentan de la capacidad."""
        domain = [('project_id', '!=', False)]
        fields_map = self.env['account.analytic.line']._fields
        for field in ('holiday_id', 'global_leave_id'):
            if field in fields_map:
                domain.append((field, '=', False))
        return domain

    def _gross_capacity(self, employee, week_start, week_end):
        calendar = employee.resource_calendar_id or employee.company_id.resource_calendar_id
        if not calendar:
            return 0.0
        tz = pytz.timezone(employee.tz or calendar.tz or 'UTC')
        start = tz.localize(datetime.combine(week_start, time.min))
        end = tz.localize(datetime.combine(week_end + timedelta(days=1), time.min))
        return calendar.get_work_hours_count(start, end, compute_leaves=False)

    @api.model
    def _refresh(self, date_from, date_to, employees=None):
        """Recalcula las semanas (lunes a domingo) entre date_from y date_to de cada consultor."""
        employees = (employees or self._get_consultants()).sudo()
        if not employees:
            return self.browse()
        reserve = self.env.company.planning_support_reserve / 100.0
        registration_threshold = self.env.company.timesheet_registration_threshold / 100.0
        records = self.browse()
        week_start = self._get_week_start(date_from)
        while week_start <= date_to:
            week_end = week_start + timedelta(days=6)
            capacity_data = employees._get_planning_capacity(week_start, week_end)
            registered = {}
            by_type = {}
            by_project = {}
            for employee, hour_type, project, hours in self.env['account.analytic.line'].sudo()._read_group(
                [
                    ('employee_id', 'in', employees.ids),
                    ('date', '>=', week_start),
                    ('date', '<=', week_end),
                ] + self._get_worked_timesheet_domain(),
                ['employee_id', 'hour_type', 'project_id'],
                ['unit_amount:sum'],
            ):
                registered[employee.id] = registered.get(employee.id, 0.0) + hours
                key = (employee.id, hour_type)
                by_type[key] = by_type.get(key, 0.0) + hours
                key = (employee.id, project.id)
                by_project[key] = by_project.get(key, 0.0) + hours
            projects = {}
            for resource, project in self.env['planning.slot'].sudo()._read_group(
                [
                    ('resource_id', 'in', employees.resource_id.ids),
                    ('project_id', '!=', False),
                    ('start_datetime', '<', datetime.combine(week_end + timedelta(days=1), time.min)),
                    ('end_datetime', '>', datetime.combine(week_start, time.min)),
                ],
                ['resource_id', 'project_id'],
            ):
                projects.setdefault(resource.id, set()).add(project.id)
            existing = {
                record.employee_id.id: record for record in self.sudo().search([
                    ('employee_id', 'in', employees.ids),
                    ('week_start', '=', week_start),
                ])
            }
            for employee in employees:
                values = capacity_data[employee.id]
                gross = self._gross_capacity(employee, week_start, week_end)
                available = values['capacity']
                support = available * reserve
                net = available - support
                planned = values['occupied']
                hours = registered.get(employee.id, 0.0)
                allocation = employees._get_planning_utilization(planned, net)
                billable = by_type.get((employee.id, 'billable'), 0.0)
                planned_projects = projects.get(employee.resource_id.id, set())
                unplanned = sum(
                    amount for (employee_id, project_id), amount in by_project.items()
                    if employee_id == employee.id and project_id not in planned_projects
                )
                vals = {
                    'employee_id': employee.id,
                    'user_id': employee.user_id.id,
                    'manager_user_id': employee.parent_id.user_id.id,
                    'company_id': employee.company_id.id,
                    'week_start': week_start,
                    'week_end': week_end,
                    'process_id': employee.process_id.id,
                    'seniority': employee.seniority,
                    'department_id': employee.department_id.id,
                    'capacity': gross,
                    'absence_hours': max(gross - available, 0.0),
                    'support_reserve_hours': support,
                    'net_capacity': net,
                    'planned_hours': planned,
                    'registered_hours': hours,
                    'free_hours': net - planned,
                    'allocation_rate': allocation,
                    'utilization_rate': employees._get_planning_utilization(hours, net),
                    'billable_hours': billable,
                    'support_hours': by_type.get((employee.id, 'support'), 0.0),
                    'unplanned_hours': unplanned,
                    'billability_rate': employees._get_planning_utilization(billable, net),
                    'unplanned_rate': unplanned / hours * 100.0 if hours else 0.0,
                    'plan_compliance_rate': (hours - unplanned) / planned * 100.0 if planned else 0.0,
                    'load_status': self._get_status(allocation),
                    'project_count': len(projects.get(employee.resource_id.id, ())),
                    'registration_ok': hours >= net * registration_threshold,
                }
                record = existing.get(employee.id)
                if record:
                    record.write(vals)
                else:
                    record = self.sudo().create(vals)
                records |= record
            week_start += timedelta(days=7)
        return records

    @api.model
    def _cron_refresh(self):
        today = fields.Date.context_today(self)
        week = self._get_week_start(today)
        self._refresh(week - timedelta(weeks=WEEKS_BACK), week + timedelta(weeks=WEEKS_AHEAD, days=6))
        self._notify_overloads(week + timedelta(weeks=1))

    @api.model
    def action_refresh(self):
        self._cron_refresh()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    def _schedule_once(self, user, summary, note):
        """Programa una actividad por consultor y semana, sin repetirla si ya está pendiente."""
        self.ensure_one()
        if not user or self.activity_ids.filtered(lambda a: a.user_id == user and a.summary == summary):
            return
        self.activity_schedule(
            'mail.mail_activity_data_todo',
            user_id=user.id,
            summary=summary,
            note=note,
        )

    @api.model
    def _cron_timesheet_reminder(self):
        """Lunes 10:00: consultores que no registraron el mínimo de horas de la semana anterior."""
        today = fields.Date.context_today(self)
        last_week = self._get_week_start(today) - timedelta(weeks=1)
        rows = self._refresh(last_week, last_week + timedelta(days=6))
        for row in rows.filtered(lambda r: r.net_capacity > 0 and not r.registration_ok):
            summary = _('Registro de horas pendiente: semana del %s') % format_date(self.env, row.week_start)
            note = _('%(employee)s registró %(hours).1f h de %(capacity).1f h de capacidad neta.') % {
                'employee': row.employee_id.name,
                'hours': row.registered_hours,
                'capacity': row.net_capacity,
            }
            row._schedule_once(row.user_id, summary, note)
            row._schedule_once(row.manager_user_id, summary, note)
        return rows

    @api.model
    def _notify_overloads(self, week_start):
        """Avisa al jefe directo de los consultores sobrecargados en la semana indicada."""
        threshold = self.env.company.planning_overload_threshold
        rows = self.sudo().search([
            ('week_start', '=', week_start),
            ('allocation_rate', '>', threshold),
        ])
        for row in rows:
            summary = _('Sobrecarga: semana del %s') % format_date(self.env, row.week_start)
            note = _('%(employee)s tiene %(planned).1f h planificadas sobre %(capacity).1f h (%(rate).1f %%).') % {
                'employee': row.employee_id.name,
                'planned': row.planned_hours,
                'capacity': row.net_capacity,
                'rate': row.allocation_rate,
            }
            row._schedule_once(row.manager_user_id, summary, note)
        return rows

    def action_open_slots(self):
        """Detalle de los turnos que forman las horas planificadas de la semana."""
        self.ensure_one()
        tz = pytz.timezone(self.employee_id.tz or 'UTC')
        start = tz.localize(datetime.combine(self.week_start, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        end = tz.localize(datetime.combine(self.week_end + timedelta(days=1), time.min)).astimezone(pytz.utc).replace(tzinfo=None)
        return {
            'type': 'ir.actions.act_window',
            'name': _('Turnos de %s') % self.display_name,
            'res_model': 'planning.slot',
            'view_mode': 'list,gantt,form',
            'views': [(False, 'list'), (False, 'gantt'), (False, 'form')],
            'domain': [
                ('resource_id', '=', self.employee_id.resource_id.id),
                ('start_datetime', '<', fields.Datetime.to_string(end)),
                ('end_datetime', '>', fields.Datetime.to_string(start)),
            ],
        }

    def action_open_timesheets(self):
        """Detalle de las horas registradas de la semana."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Horas de %s') % self.display_name,
            'res_model': 'account.analytic.line',
            'view_mode': 'list,form',
            'views': [(False, 'list'), (False, 'form')],
            'domain': [
                ('employee_id', '=', self.employee_id.id),
                ('date', '>=', self.week_start),
                ('date', '<=', self.week_end),
            ] + self._get_worked_timesheet_domain(),
        }

    @api.model
    def get_heatmap_data(self, date_from=None, weeks=WEEKS_AHEAD, process_id=False, seniority=False):
        """Datos del mapa de calor consultor × semana, coloreado por % de asignación."""
        weeks = max(1, min(int(weeks or WEEKS_AHEAD), 26))
        start = self._get_week_start(fields.Date.to_date(date_from) if date_from else fields.Date.context_today(self))
        week_starts = [start + timedelta(weeks=index) for index in range(weeks)]
        domain = [('week_start', 'in', week_starts)]
        if process_id:
            domain += ['|', ('process_id', '=', int(process_id)), ('employee_id.secondary_process_ids', 'in', [int(process_id)])]
        if seniority:
            domain.append(('seniority', '=', seniority))
        rows = {}
        for record in self.search(domain, order='employee_id, week_start'):
            row = rows.setdefault(record.employee_id.id, {
                'employee_id': record.employee_id.id,
                'name': record.employee_id.name,
                'process': record.process_id.name or '',
                'cells': {},
            })
            row['cells'][fields.Date.to_string(record.week_start)] = {
                'id': record.id,
                'rate': round(record.allocation_rate, 1),
                'status': record.load_status,
                'planned': round(record.planned_hours, 1),
                'net': round(record.net_capacity, 1),
                'free': round(record.free_hours, 1),
            }
        status_labels = dict(LOAD_STATUS_SELECTION)
        return {
            'weeks': [
                {'key': fields.Date.to_string(week), 'label': format_date(self.env, week, date_format='dd MMM')}
                for week in week_starts
            ],
            'rows': sorted(rows.values(), key=lambda r: r['name']),
            'legend': [{'status': key, 'label': status_labels[key]} for key, _label in LOAD_STATUS_SELECTION],
            'processes': [
                {'id': process.id, 'name': process.name}
                for process in self.env['project.process'].search([])
            ],
            'date_from': fields.Date.to_string(start),
        }

    @api.model
    def _get_sellable_status(self, ratio):
        if ratio < 10:
            return 'low'
        if ratio < 25:
            return 'medium'
        return 'high'

    @api.model
    def get_sellable_capacity(self, horizons=(4, 8, 12)):
        """Horas libres por especialidad en las próximas semanas (CA-17).

        Suma las horas libres de los consultores que tienen la especialidad como principal o
        secundaria; las semanas en sobrecarga no aportan horas negativas.
        """
        week = self._get_week_start(fields.Date.context_today(self))
        horizons = sorted({int(h) for h in horizons})
        records = self.sudo().search([
            ('week_start', '>=', week),
            ('week_start', '<', week + timedelta(weeks=horizons[-1])),
        ])
        rows = []
        for process in self.env['project.process'].sudo().search([]):
            consultants = records.employee_id.filtered(
                lambda e: process in (e.process_id | e.secondary_process_ids)
            )
            if not consultants:
                continue
            cells = []
            for horizon in horizons:
                limit = week + timedelta(weeks=horizon)
                weeks = records.filtered(lambda r: r.employee_id in consultants and r.week_start < limit)
                free = sum(max(r.free_hours, 0.0) for r in weeks)
                net = sum(weeks.mapped('net_capacity'))
                ratio = free / net * 100.0 if net else 0.0
                cells.append({
                    'horizon': horizon,
                    'free': round(free, 1),
                    'net': round(net, 1),
                    'ratio': round(ratio, 1),
                    'status': self._get_sellable_status(ratio),
                    'week_from': fields.Date.to_string(week),
                    'week_to': fields.Date.to_string(limit - timedelta(days=1)),
                })
            rows.append({
                'process_id': process.id,
                'name': process.name,
                'consultants': len(consultants),
                'employee_ids': consultants.ids,
                'cells': cells,
            })
        return {
            'horizons': horizons,
            'rows': rows,
        }

    @api.model
    def get_pmo_dashboard(self, manager_id=False):
        """Tablero PMO: proyectos activos, fases en curso y retrasadas, utilización y sobrecargas (CA-12)."""
        Task = self.env['project.task']
        today = fields.Date.context_today(self)
        week = self._get_week_start(today)
        phase_domain = [('is_phase', '=', True), ('project_id.active', '=', True)]
        if manager_id:
            phase_domain.append(('project_id.user_id', '=', int(manager_id)))
        open_phase_domain = phase_domain + [('phase_state', 'not in', ('done', 'canceled'))]
        open_phases = Task.search(open_phase_domain)
        delayed = open_phases.filtered(lambda t: t.phase_state == 'delayed').sorted('date_deadline')
        current = self.search([('week_start', '=', week)], order='allocation_rate desc')
        now = fields.Datetime.now()

        def window(name, model, domain, view_id=False):
            return {'name': name, 'res_model': model, 'domain': domain, 'view_id': view_id}

        phase_tree = self.env.ref('project_odone.project_task_phase_tree_view').id
        overloaded = current.filtered(lambda r: r.load_status == 'overloaded')
        bench = current.filtered(lambda r: r.load_status == 'available')
        kpis = [
            {
                'key': 'projects', 'label': _('Proyectos activos'), 'value': len(open_phases.project_id),
                'action': window(_('Proyectos activos'), 'project.project', [('id', 'in', open_phases.project_id.ids)]),
            },
            {
                'key': 'in_progress', 'label': _('Fases en curso'),
                'value': len(open_phases.filtered(lambda t: t.phase_state == 'in_progress')),
                'action': window(_('Fases en curso'), 'project.task', phase_domain + [('phase_state', '=', 'in_progress')], phase_tree),
            },
            {
                'key': 'delayed', 'label': _('Fases retrasadas'), 'value': len(delayed), 'danger': bool(delayed),
                'action': window(_('Fases retrasadas'), 'project.task', phase_domain + [('phase_state', '=', 'delayed')], phase_tree),
            },
            {
                'key': 'utilization', 'label': _('Asignación promedio (semana)'),
                'value': '%.1f %%' % (sum(current.mapped('allocation_rate')) / len(current) if current else 0.0),
                'action': window(_('Capacidad de la semana'), 'project.capacity.week', [('week_start', '=', week)]),
            },
            {
                'key': 'billability', 'label': _('Facturabilidad (semana)'),
                'value': '%.1f %%' % (
                    sum(current.mapped('billable_hours')) / sum(current.mapped('net_capacity')) * 100.0
                    if sum(current.mapped('net_capacity')) else 0.0
                ),
                'action': window(_('Facturabilidad de la semana'), 'project.capacity.week', [('week_start', '=', week)]),
            },
            {
                'key': 'overloaded', 'label': _('Consultores sobrecargados'), 'value': len(overloaded),
                'danger': bool(overloaded),
                'action': window(_('Sobrecargados'), 'project.capacity.week', [('id', 'in', overloaded.ids)]),
            },
            {
                'key': 'bench', 'label': _('Consultores en banca'), 'value': len(bench),
                'action': window(_('En banca'), 'project.capacity.week', [('id', 'in', bench.ids)]),
            },
        ]
        managers = self.env['res.users'].search([
            ('id', 'in', Task.search([('is_phase', '=', True)]).project_id.user_id.ids),
        ])
        return {
            'kpis': kpis,
            'delayed_phases': [{
                'id': phase.id,
                'project': phase.project_id.name,
                'phase': phase.project_phase_id.name or phase.name,
                'manager': phase.project_id.user_id.name or '',
                'deadline': format_date(self.env, phase.date_deadline.date()) if phase.date_deadline else '',
                'days_late': (now - phase.date_deadline).days if phase.date_deadline else 0,
                'progress': round(phase.phase_progress, 1),
            } for phase in delayed[:50]],
            'consultants': [{
                'id': row.id,
                'name': row.employee_id.name,
                'process': row.process_id.name or '',
                'planned': round(row.planned_hours, 1),
                'registered': round(row.registered_hours, 1),
                'net': round(row.net_capacity, 1),
                'rate': round(row.allocation_rate, 1),
                'utilization': round(row.utilization_rate, 1),
                'billability': round(row.billability_rate, 1),
                'status': row.load_status,
                'status_label': dict(LOAD_STATUS_SELECTION).get(row.load_status, ''),
            } for row in current],
            'sellable': self.get_sellable_capacity(),
            'managers': [{'id': user.id, 'name': user.name} for user in managers],
            'manager_id': int(manager_id) if manager_id else False,
            'week_label': format_date(self.env, week),
        }
