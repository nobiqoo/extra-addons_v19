# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    dian_ai_default_product_id = fields.Many2one(
        'product.product', 'Producto por defecto (agente DIAN)', company_dependent=True,
        domain=[('purchase_ok', '=', True)],
        help='Producto que usa el agente de causación en las facturas sin orden de compra '
             'cuando una línea del XML no coincide con ningún producto por su código.')
