# -*- coding: utf-8 -*-
from odoo import fields, models


class MrpBomLine(models.Model):
    _inherit = 'mrp.bom.line'

    safra_formula_id = fields.Many2one(
        'safra.formula', string='Fórmula', index='btree_not_null', ondelete='set null',
        help='Fórmula que calcula esta línea en la orden de fabricación. El producto de la línea es solo '
             'representativo: el real (y su cantidad y cortes) se resuelve con lo elegido en el portal.')
    safra_formula_field_id = fields.Many2one(related='safra_formula_id.field_id', string='Campo general')
