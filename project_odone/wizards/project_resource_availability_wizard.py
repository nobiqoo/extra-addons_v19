# -*- coding: utf-8 -*-

from odoo import models, fields, api, _
from odoo.exceptions import ValidationError

from ..models.hr_employee import SENIORITY_SELECTION

TOP_CANDIDATES = 3


class ProjectResourceAvailabilityWizard(models.TransientModel):
    _name = 'project.resource.availability.wizard'
    _description = 'Disponibilidad de recursos'

    project_id = fields.Many2one(
        comodel_name='project.project',
        string='Proyecto',
    )
    process_id = fields.Many2one(
        comodel_name='project.process',
        string='Especialidad',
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
    required_hours = fields.Float(
        string='Horas requeridas',
        help='Horas que necesita el proyecto en el rango. Sirve para simular un proyecto nuevo '
             'sin crear turnos: calcula la utilización resultante y si el consultor es viable.',
    )
    line_ids = fields.One2many(
        comodel_name='project.resource.availability.line',
        inverse_name='wizard_id',
        string='Consultores',
    )

    @api.depends('project_id')
    def _compute_dates(self):
        today = fields.Date.context_today(self)
        for wizard in self:
            wizard.date_from = wizard.project_id.date_start or wizard.date_from or today
            wizard.date_to = wizard.project_id.date or wizard.date_to or fields.Date.add(today, weeks=4)

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for wizard in self:
            if wizard.date_from > wizard.date_to:
                raise ValidationError(_('La fecha inicial debe ser anterior a la fecha final.'))

    def _get_candidate_employees(self):
        return self.env['hr.employee'].sudo().search([
            ('company_id', '=', self.env.company.id),
            '|', ('process_id', '!=', False), ('secondary_process_ids', '!=', False),
        ])

    def action_compute(self):
        self.ensure_one()
        company = self.env.company
        threshold = company.planning_overload_threshold
        employees = self._get_candidate_employees()
        capacity_data = employees._get_planning_capacity(self.date_from, self.date_to)
        project_resources = self.env['planning.slot'].sudo().search([
            ('project_id', '=', self.project_id.id),
            ('resource_id', 'in', employees.resource_id.ids),
        ]).resource_id if self.project_id else self.env['resource.resource']

        lines = []
        for employee in employees:
            values = capacity_data[employee.id]
            capacity, occupied, free = values['capacity'], values['occupied'], values['free']
            utilization = values['utilization']
            specialty_match = self.process_id in (employee.process_id | employee.secondary_process_ids)
            resulting_utilization = employees._get_planning_utilization(occupied + self.required_hours, capacity)
            feasible = free > 0 and free >= self.required_hours
            if utilization > 100:
                availability = 'overloaded'
            elif free <= 0:
                availability = 'no_room'
            elif utilization >= 80:
                availability = 'tight'
            else:
                availability = 'available'
            if not specialty_match:
                viability = 'no_match'
            elif feasible:
                viability = 'viable'
            else:
                viability = 'no_room'
            continuity = employee.resource_id in project_resources
            score = (
                100000 * int(specialty_match)
                + 10 * free
                + company.planning_score_seniority_weight * int(employee.seniority or 0)
                + company.planning_score_continuity_weight * int(continuity)
                - company.planning_score_cost_weight * employee.hourly_cost
            )
            lines.append({
                'employee_id': employee.id,
                'employee_process_id': employee.process_id.id,
                'seniority': employee.seniority,
                'hourly_cost': employee.hourly_cost,
                'specialty_match': specialty_match,
                'capacity': capacity,
                'occupied': occupied,
                'free': free,
                'utilization': utilization,
                'availability': availability,
                'resulting_utilization': resulting_utilization,
                'overload': resulting_utilization > threshold,
                'feasible': feasible,
                'viability': viability,
                'continuity': continuity,
                'score': score,
            })

        lines.sort(key=lambda line: (-line['score'], line['employee_id']))
        top = 0
        for rank, line in enumerate(lines, start=1):
            line['rank'] = rank
            if line['specialty_match'] and top < TOP_CANDIDATES:
                line['is_top'] = True
                top += 1
        self.line_ids = [fields.Command.clear()] + [fields.Command.create(line) for line in lines]
        return {
            'type': 'ir.actions.act_window',
            'name': _('Disponibilidad de recursos'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }


class ProjectResourceAvailabilityLine(models.TransientModel):
    _name = 'project.resource.availability.line'
    _description = 'Disponibilidad de recursos por consultor'
    _order = 'rank'

    wizard_id = fields.Many2one(
        comodel_name='project.resource.availability.wizard',
        required=True,
        ondelete='cascade',
    )
    rank = fields.Integer(
        string='Puesto',
    )
    is_top = fields.Boolean(
        string='Top 3',
    )
    employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Consultor',
    )
    employee_process_id = fields.Many2one(
        comodel_name='project.process',
        string='Especialidad principal',
    )
    seniority = fields.Selection(
        selection=SENIORITY_SELECTION,
        string='Seniority',
    )
    hourly_cost = fields.Float(
        string='Costo/hora',
    )
    specialty_match = fields.Boolean(
        string='Coincide especialidad',
    )
    capacity = fields.Float(
        string='Capacidad (h)',
    )
    occupied = fields.Float(
        string='Horas ocupadas',
    )
    free = fields.Float(
        string='Horas libres',
    )
    utilization = fields.Float(
        string='% utilización',
    )
    availability = fields.Selection(
        selection=[
            ('overloaded', 'Sobrecargado'),
            ('no_room', 'Sin cupo'),
            ('tight', 'Ajustado'),
            ('available', 'Disponible'),
        ],
        string='Disponibilidad',
    )
    resulting_utilization = fields.Float(
        string='% utilización resultante',
    )
    overload = fields.Boolean(
        string='¿Sobrecarga?',
    )
    feasible = fields.Boolean(
        string='Factible',
    )
    viability = fields.Selection(
        selection=[
            ('viable', 'Viable'),
            ('no_room', 'Especialidad OK / sin cupo'),
            ('no_match', 'Especialidad no coincide'),
        ],
        string='Viabilidad',
    )
    continuity = fields.Boolean(
        string='Ya trabaja en el proyecto',
    )
    score = fields.Float(
        string='Score',
    )
