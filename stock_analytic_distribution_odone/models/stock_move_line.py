# -*- coding: utf-8 -*-
from odoo import api, models


class StockMoveLine(models.Model):
    _name = 'stock.move.line'
    _inherit = ['stock.move.line', 'analytic.mixin']

    @api.depends('move_id.inventory_analytic_distribution')
    def _compute_analytic_distribution(self):
        for line in self:
            line.analytic_distribution = line.move_id.inventory_analytic_distribution or line.analytic_distribution
