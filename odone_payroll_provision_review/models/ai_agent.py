# -*- coding: utf-8 -*-
from odoo import fields, models


class AiAgent(models.Model):
    _inherit = 'ai.agent'

    provision_price_input = fields.Float(
        string='Precio de entrada (USD por millón de tokens)', digits=(16, 4),
        help='Para estimar el costo de las consultas de la revisión de provisiones.')
    provision_price_output = fields.Float(
        string='Precio de salida (USD por millón de tokens)', digits=(16, 4))
