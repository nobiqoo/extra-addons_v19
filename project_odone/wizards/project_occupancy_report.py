# -*- coding: utf-8 -*-

from datetime import timedelta

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date

from ..models.project_capacity_week import LOAD_STATUS_SELECTION


class ProjectOccupancyReport(models.TransientModel):
    _name = 'project.occupancy.report'
    _description = 'Informe de ocupación'

    date_from = fields.Date(
        string='Desde',
        required=True,
        default=lambda self: fields.Date.start_of(fields.Date.context_today(self), 'month'),
    )
    date_to = fields.Date(
        string='Hasta',
        required=True,
        default=lambda self: fields.Date.end_of(fields.Date.context_today(self), 'month'),
    )
    role_ids = fields.Many2many(
        comodel_name='planning.role',
        relation='project_occupancy_report_role_rel',
        string='Roles',
        help='Vacío: todos los roles. Se configuran en Servicio de campo → Configuración → Roles.',
    )
    # Perfil público (mismos ids): en 19 hr.employee solo lo lee RR. HH. y el informe lo usa Servicio de campo
    employee_ids = fields.Many2many(
        comodel_name='hr.employee.public',
        relation='project_occupancy_report_employee_rel',
        column2='hr_employee_id',
        string='Personas',
        domain="[('user_id', '!=', False)]",
        help='Vacío: todas las personas con usuario activo que tengan alguno de los roles.',
    )
    is_current = fields.Boolean(
        help='Último informe generado por el usuario: es el que se ve al recargar la página, cuando la '
             'lista pierde el filtro del informe desde el que se abrió.',
    )
    line_ids = fields.One2many(
        comodel_name='project.occupancy.report.line',
        inverse_name='report_id',
        string='Resumen',
    )
    task_ids = fields.One2many(
        comodel_name='project.occupancy.report.task',
        inverse_name='report_id',
        string='Detalle',
    )

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for report in self:
            if report.date_from > report.date_to:
                raise ValidationError(_('La fecha inicial debe ser anterior a la fecha final.'))

    @api.depends('date_from', 'date_to')
    def _compute_display_name(self):
        for report in self:
            report.display_name = _('Ocupación del %s al %s') % (
                format_date(self.env, report.date_from), format_date(self.env, report.date_to),
            )

    def _get_employees(self):
        self.ensure_one()
        domain = [('user_id.active', '=', True), ('company_id', 'in', self.env.companies.ids)]
        if self.role_ids:
            domain.append(('resource_id.role_ids', 'in', self.role_ids.ids))
        if self.employee_ids:
            domain.append(('id', 'in', self.employee_ids.ids))
        return self.env['hr.employee'].sudo().search(domain, order='name')

    def _compute_lines(self):
        self.ensure_one()
        employees = self._get_employees()
        if not employees:
            raise UserError(_(
                'No hay personas con usuario activo que cumplan el filtro. Revise los roles en '
                'Servicio de campo → Configuración → Roles.'
            ))
        self.line_ids.unlink()
        self.search([('is_current', '=', True), ('create_uid', '=', self.env.uid)]).is_current = False
        self.is_current = True
        get_status = self.env['project.capacity.week']._get_status
        occupancy = employees._get_occupancy(self.date_from, self.date_to)
        vals_list = []
        for employee in employees:
            values = occupancy[employee.id]
            tasks = values['tasks']
            work_hours = values['work_hours']
            rate = values['occupied_hours'] / work_hours * 100.0 if work_hours else 0.0
            assigned_rate = values['assigned_hours'] / work_hours * 100.0 if work_hours else 0.0
            role = employee._get_main_planning_role()
            ignored_tasks = values['ignored_tasks']
            vals_list.append({
                'report_id': self.id,
                'employee_id': employee.id,
                'role_id': role.id,
                'role_names': ', '.join((role | employee.resource_id.role_ids).mapped('name')),
                'work_hours': work_hours,
                'holiday_hours': values['holiday_hours'],
                'absence_hours': values['absence_hours'],
                'assigned_hours': values['assigned_hours'],
                'overlap_hours': values['overlap_hours'],
                'occupied_hours': values['occupied_hours'],
                'available_hours': work_hours - values['occupied_hours'],
                'occupancy_rate': rate,
                'status': get_status(assigned_rate if assigned_rate > 100 else rate),
                'task_count': len(tasks),
                'ignored_hours': sum(task_values['hours'] for task_values in ignored_tasks),
                'ignored_task_names': ', '.join(
                    task_values['task'].code or task_values['task'].name for task_values in ignored_tasks
                ),
                'project_count': len({values['task'].project_id.id for values in tasks}),
                'free_day_count': len(values['free_days']),
                'free_days': self._format_days(values['free_days']),
                'partial_days': ', '.join(
                    '%s (%s h)' % (format_date(self.env, day, date_format='d MMM'), '%g' % round(hours, 1))
                    for day, hours in values['partial_days']
                ),
                'task_ids': [fields.Command.create({
                    'report_id': self.id,
                    'employee_id': employee.id,
                    'role_id': role.id,
                    'project_id': task_values['task'].project_id.id,
                    'task_id': task_values['task'].id,
                    'date_start': task_values['task'].planned_date_begin,
                    'date_end': task_values['task'].date_deadline,
                    'hours': task_values['hours'],
                    'overlap_hours': task_values['overlap_hours'],
                    'overlap_task_names': ', '.join(
                        task.code or task.name for task in task_values['overlap_tasks']
                    ),
                }) for task_values in tasks],
            })
        self.env['project.occupancy.report.line'].create(vals_list)

    @api.model
    def _format_days(self, days):
        """Días seguidos como rango: «18–22 ene., 27 ene.»."""
        ranges = []
        for day in days:
            if ranges and day - ranges[-1][1] == timedelta(days=1):
                ranges[-1][1] = day
            else:
                ranges.append([day, day])
        labels = []
        for first, last in ranges:
            label = format_date(self.env, last, date_format='d MMM')
            if first != last:
                label = '%s–%s' % (
                    first.day if first.month == last.month else format_date(self.env, first, date_format='d MMM'),
                    label,
                )
            labels.append(label)
        return ', '.join(labels)

    def action_view_summary(self):
        self._compute_lines()
        return self._get_summary_action()

    def action_view_detail(self):
        self._compute_lines()
        return self._get_detail_action()

    def action_export_xlsx(self):
        self._compute_lines()
        return self._get_xlsx_action()

    def _get_summary_action(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('project_odone.action_project_occupancy_report_line')
        action.update({
            'name': self.display_name,
            'display_name': self.display_name,
            'domain': [('report_id', '=', self.id)],
            'context': {'occupancy_report_id': self.id},
        })
        return action

    def _get_detail_action(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('project_odone.action_project_occupancy_report_task')
        name = _('Detalle: %s') % self.display_name
        action.update({
            'name': name,
            'display_name': name,
            'domain': [('report_id', '=', self.id)],
            'context': {
                'occupancy_report_id': self.id,
                'search_default_group_employee': 1,
            },
        })
        return action

    def _get_xlsx_action(self):
        self.ensure_one()
        return self.env.ref('project_odone.action_report_project_occupancy_xlsx').report_action(self, config=False)

    @api.model
    def _get_context_report(self):
        """Informe desde el que se abrió la lista (los botones del encabezado no llevan registros)."""
        report = self.browse(self.env.context.get('occupancy_report_id')).exists() \
            or self.search([('is_current', '=', True), ('create_uid', '=', self.env.uid)], limit=1)
        if not report:
            raise UserError(_('El informe ya expiró. Genérelo de nuevo desde Informes → Ocupación.'))
        return report


class ProjectOccupancyReportLine(models.TransientModel):
    _name = 'project.occupancy.report.line'
    _description = 'Ocupación por persona'
    _order = 'occupancy_rate desc, id'
    _rec_name = 'employee_id'

    report_id = fields.Many2one(
        comodel_name='project.occupancy.report',
        required=True,
        index=True,
        ondelete='cascade',
    )
    date_from = fields.Date(
        related='report_id.date_from',
    )
    date_to = fields.Date(
        related='report_id.date_to',
    )
    employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Persona',
        ondelete='cascade',
    )
    role_id = fields.Many2one(
        comodel_name='planning.role',
        string='Rol principal',
        ondelete='set null',
    )
    role_names = fields.Char(
        string='Roles',
    )
    work_hours = fields.Float(
        string='Horas laborables',
        help='Horario de la persona menos festivos y ausencias aprobadas.',
    )
    holiday_hours = fields.Float(
        string='Festivos (h)',
    )
    absence_hours = fields.Float(
        string='Ausencias (h)',
    )
    assigned_hours = fields.Float(
        string='Total horas asignadas',
        help='Suma de las horas de todas las tareas, aunque estén a la misma hora.',
    )
    overlap_hours = fields.Float(
        string='Horas cruzadas',
        help='Horas repetidas porque hay dos o más tareas al mismo tiempo. '
             'Total asignadas = ocupadas + cruzadas.',
    )
    occupied_hours = fields.Float(
        string='Horas ocupadas',
        help='Horas del calendario con al menos una tarea; si se cruzan tareas, la hora cuenta una sola vez.',
    )
    available_hours = fields.Float(
        string='Horas disponibles',
    )
    occupancy_rate = fields.Float(
        string='% ocupación',
        aggregator='avg',
    )
    status = fields.Selection(
        selection=LOAD_STATUS_SELECTION,
        string='Estado',
        help='Sobrecarga: el total de horas asignadas supera las laborables. '
             'Ocupado: 80 % o más. Balanceado: desde 40 %. Disponible: menos de 40 %.',
    )
    task_count = fields.Integer(
        string='Tareas',
    )
    ignored_hours = fields.Float(
        string='Horas que no cuentan',
        help='Horas de las tareas con una etiqueta que no ocupa al rol de la persona. '
             'Se configura en Servicio de campo → Configuración → Roles.',
    )
    ignored_task_names = fields.Char(
        string='Tareas que no cuentan',
    )
    project_count = fields.Integer(
        string='Proyectos',
    )
    free_day_count = fields.Integer(
        string='Días libres',
    )
    free_days = fields.Char(
        string='Cuáles días libres',
        help='Días laborables sin ninguna tarea.',
    )
    partial_days = fields.Char(
        string='Días con horas libres',
        help='Días con alguna tarea en los que todavía quedan horas.',
    )
    summary = fields.Char(
        string='Conclusión',
        compute='_compute_summary',
    )
    task_ids = fields.One2many(
        comodel_name='project.occupancy.report.task',
        inverse_name='line_id',
        string='Tareas asignadas',
    )

    @api.depends('occupied_hours', 'work_hours', 'overlap_hours', 'free_days', 'ignored_task_names', 'ignored_hours')
    def _compute_summary(self):
        for line in self:
            text = _('Ocupada %(occupied)g de %(work)g horas laborables (%(rate)d %%).') % {
                'occupied': round(line.occupied_hours, 1),
                'work': round(line.work_hours, 1),
                'rate': round(line.occupancy_rate),
            }
            if round(line.overlap_hours, 1):
                text += ' ' + _('Tiene %g horas con tareas cruzadas.') % round(line.overlap_hours, 1)
            if line.free_days:
                text += ' ' + _('Días libres: %s') % line.free_days
            else:
                text += ' ' + _('No tiene días libres.')
            if line.ignored_task_names:
                text += ' ' + _('No cuentan por su etiqueta: %(tasks)s (%(hours)g h).') % {
                    'tasks': line.ignored_task_names, 'hours': round(line.ignored_hours, 1),
                }
            line.summary = text

    @api.model
    def action_view_detail(self, *args):
        return self.env['project.occupancy.report']._get_context_report()._get_detail_action()

    @api.model
    def action_export_xlsx(self, *args):
        return self.env['project.occupancy.report']._get_context_report()._get_xlsx_action()


class ProjectOccupancyReportTask(models.TransientModel):
    _name = 'project.occupancy.report.task'
    _description = 'Ocupación por tarea'
    _order = 'employee_id, date_start, id'
    _rec_name = 'task_id'

    report_id = fields.Many2one(
        comodel_name='project.occupancy.report',
        required=True,
        index=True,
        ondelete='cascade',
    )
    line_id = fields.Many2one(
        comodel_name='project.occupancy.report.line',
        required=True,
        index=True,
        ondelete='cascade',
    )
    employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Persona',
        ondelete='cascade',
    )
    role_id = fields.Many2one(
        comodel_name='planning.role',
        string='Rol principal',
        ondelete='set null',
    )
    project_id = fields.Many2one(
        comodel_name='project.project',
        string='Proyecto',
        ondelete='cascade',
    )
    task_id = fields.Many2one(
        comodel_name='project.task',
        string='Tarea',
        ondelete='cascade',
    )
    stage_id = fields.Many2one(
        related='task_id.stage_id',
    )
    date_start = fields.Datetime(
        string='Inicio planeado',
    )
    date_end = fields.Datetime(
        string='Fin planeado',
    )
    hours = fields.Float(
        string='Horas en el periodo',
        help='Duración planeada dentro del periodo y del horario laborable de la persona.',
    )
    overlap_hours = fields.Float(
        string='Horas en cruce',
        help='Horas de esta tarea que coinciden con otra tarea de la misma persona.',
        aggregator=None,
    )
    overlap_task_names = fields.Char(
        string='Se cruza con',
    )

    def action_open_task(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'project.task',
            'res_id': self.task_id.id,
            'views': [(False, 'form')],
            'context': {'fsm_mode': True},
        }

    @api.model
    def action_view_summary(self, *args):
        return self.env['project.occupancy.report']._get_context_report()._get_summary_action()

    @api.model
    def action_export_xlsx(self, *args):
        return self.env['project.occupancy.report']._get_context_report()._get_xlsx_action()
