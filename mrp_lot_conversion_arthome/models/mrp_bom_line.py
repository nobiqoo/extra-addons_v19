# -*- coding: utf-8 -*-

from odoo import api, models


class MrpBomLine(models.Model):
    _inherit = 'mrp.bom.line'

    @api.constrains('bom_id', 'product_id')
    def _check_lot_conversion_arthome(self):
        for bom in self.bom_id.filtered('is_lot_conversion'):
            bom._check_lot_conversion_rules_arthome()
