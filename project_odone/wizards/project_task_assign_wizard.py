# -*- coding: utf-8 -*-

from datetime import datetime, time

import pytz

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError


class ProjectTaskAssignWizard(models.TransientModel):
    _name = 'project.task.assign.wizard'
    _description = 'Asignar consultores a una fase'

    task_id = fields.Many2one(
        comodel_name='project.task',
        string='Tarea / fase',
        required=True,
    )
    project_id = fields.Many2one(
        related='task_id.project_id',
    )
    # Perfil público (mismos ids): en 19 hr.employee solo lo lee RR. HH. y asignan los gerentes de proyecto
    employee_ids = fields.Many2many(
        comodel_name='hr.employee.public',
        string='Consultores',
        required=True,
    )
    role_id = fields.Many2one(
        comodel_name='planning.role',
        string='Rol',
        help='Si se deja vacío se usa el rol por defecto de cada consultor.',
    )
    hours_per_week = fields.Float(
        string='Horas por semana',
        required=True,
    )
    date_from = fields.Date(
        string='Desde',
        required=True,
        compute='_compute_dates',
        store=True,
        readonly=False,
        precompute=True,
    )
    date_to = fields.Date(
        string='Hasta',
        required=True,
        compute='_compute_dates',
        store=True,
        readonly=False,
        precompute=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Borrador'),
            ('warning', 'Sobrecarga'),
        ],
        default='draft',
    )
    overload_line_ids = fields.One2many(
        comodel_name='project.task.assign.wizard.overload',
        inverse_name='wizard_id',
        string='Sobrecargas',
    )

    @api.depends('task_id')
    def _compute_dates(self):
        for wizard in self:
            task = wizard.task_id
            wizard.date_from = (
                fields.Datetime.context_timestamp(wizard, task.planned_date_begin).date()
                if task.planned_date_begin else fields.Date.context_today(wizard)
            )
            wizard.date_to = (
                fields.Datetime.context_timestamp(wizard, task.date_deadline).date()
                if task.date_deadline else wizard.date_from
            )

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise ValidationError(_('La fecha inicial debe ser anterior a la fecha final.'))

    @api.onchange('employee_ids', 'hours_per_week', 'date_from', 'date_to')
    def _onchange_reset_overloads(self):
        self.state = 'draft'
        self.overload_line_ids = [fields.Command.clear()]

    def _get_employees(self):
        return self.env['hr.employee'].sudo().browse(self.employee_ids.ids)

    def _get_allocated_percentage(self, employee):
        weekly_hours = employee._get_planning_weekly_hours()
        if not weekly_hours:
            raise UserError(_('El consultor %s no tiene horario laboral.') % employee.name)
        return self.hours_per_week / weekly_hours * 100.0

    def _get_overloads(self):
        overloads = []
        for employee in self._get_employees():
            overloads += employee._get_planning_weekly_overloads(
                self.date_from, self.date_to, self._get_allocated_percentage(employee),
            )
        return overloads

    def _prepare_slot_values(self, employee):
        tz = pytz.timezone(employee.tz or 'UTC')
        start = tz.localize(datetime.combine(self.date_from, time.min)).astimezone(pytz.utc)
        end = tz.localize(datetime.combine(self.date_to, time.max)).astimezone(pytz.utc)
        return {
            'resource_id': employee.resource_id.id,
            'role_id': (self.role_id or employee.default_planning_role_id).id,
            'project_id': self.task_id.project_id.id,
            'task_id': self.task_id.id,
            'start_datetime': start.replace(tzinfo=None, microsecond=0),
            'end_datetime': end.replace(tzinfo=None, microsecond=0),
            'allocated_percentage': self._get_allocated_percentage(employee),
        }

    def action_assign(self):
        self.ensure_one()
        if self.hours_per_week <= 0:
            raise UserError(_('Indique las horas por semana.'))
        if self.state == 'draft':
            overloads = self._get_overloads()
            if overloads:
                self.write({
                    'state': 'warning',
                    'overload_line_ids': [fields.Command.clear()] + [
                        fields.Command.create(overload) for overload in overloads
                    ],
                })
                return {
                    'type': 'ir.actions.act_window',
                    'name': _('Asignar consultores'),
                    'res_model': self._name,
                    'res_id': self.id,
                    'view_mode': 'form',
                    'target': 'new',
                }
        employees = self._get_employees()
        self.env['planning.slot'].create([self._prepare_slot_values(employee) for employee in employees])
        return self.task_id.action_view_planning_slots()


class ProjectTaskAssignWizardOverload(models.TransientModel):
    _name = 'project.task.assign.wizard.overload'
    _description = 'Sobrecarga semanal al asignar consultores'
    _order = 'employee_id, week_start'

    wizard_id = fields.Many2one(
        comodel_name='project.task.assign.wizard',
        required=True,
        ondelete='cascade',
    )
    employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Consultor',
    )
    week_start = fields.Date(
        string='Semana del',
    )
    capacity = fields.Float(
        string='Capacidad (h)',
    )
    occupied = fields.Float(
        string='Horas ocupadas',
    )
    new_hours = fields.Float(
        string='Horas nuevas',
    )
    utilization = fields.Float(
        string='% utilización resultante',
    )
