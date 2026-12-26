# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    safra_formula_responsable_id = fields.Many2one(
        'res.users', string='Responsable de fórmulas (ingeniería)',
        config_parameter='safra_mrp_formula.responsable_id',
        help='Recibe la actividad cuando una orden de fabricación queda en revisión porque una fórmula falló '
             'o un grupo no tiene producto. Vacío: el primer usuario de Ingeniería de producto.')
