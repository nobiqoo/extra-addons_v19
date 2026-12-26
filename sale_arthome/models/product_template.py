# -*- coding: utf-8 -*-
from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    length_per_unit = fields.Float(
        string="Meters per Unit",
        digits='Product Unit',
        help="Length in meters of one unit of this product (e.g. a 50 m roll). It is used to compute "
             "the total length of sales orders when the product is not sold in a length unit.",
    )
