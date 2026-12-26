# -*- coding: utf-8 -*-
from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    plan_vallejo_enabled = fields.Boolean(
        string='Habilitado para Plan Vallejo',
        help='Permite marcar las líneas de compra de este producto como Plan Vallejo. '
             'No significa que todas las compras del producto consuman cupo.')
