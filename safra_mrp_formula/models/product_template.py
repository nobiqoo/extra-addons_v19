# -*- coding: utf-8 -*-
from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    safra_adc = fields.Float(
        string='ADC (m)', digits=(12, 3),
        help='Adicional de corte de la tela (m), variable «adc» de las fórmulas de LdM (Sheer: 0,04 u 0,08).')
