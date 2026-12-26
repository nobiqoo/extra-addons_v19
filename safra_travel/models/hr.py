# -*- coding: utf-8 -*-
from odoo import fields, models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    travel_analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Centro de costo de viajes',
        groups='hr.group_hr_user',
        help='Si está vacío se toma el del equipo de ventas o el del departamento.')


class HrDepartment(models.Model):
    _inherit = 'hr.department'

    travel_substitute_user_id = fields.Many2one(
        'res.users', string='Suplente del jefe (viajes)',
        help='Para empleados sin equipo de ventas: puede aprobar cuando el jefe está ausente.')
    travel_analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Centro de costo de viajes')
