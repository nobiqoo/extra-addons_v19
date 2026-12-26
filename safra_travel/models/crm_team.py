# -*- coding: utf-8 -*-
from odoo import fields, models


class CrmTeam(models.Model):
    _inherit = 'crm.team'

    travel_substitute_user_id = fields.Many2one(
        'res.users', string='Suplente del jefe (viajes)',
        help='Puede aprobar viajes, tiquetes y anticipos del equipo cuando el jefe está ausente.')
    travel_analytic_account_id = fields.Many2one(
        'account.analytic.account', string='Centro de costo de viajes')
