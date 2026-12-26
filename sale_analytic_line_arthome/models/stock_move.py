# -*- coding: utf-8 -*-

from odoo import fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    sale_business_line_id = fields.Many2one(
        related='sale_line_id.business_line_id',
        string='Business Line',
    )
    sale_analytic_distribution = fields.Json(
        related='sale_line_id.analytic_distribution',
        string='Sale Analytic Distribution',
    )
    analytic_precision = fields.Integer(
        store=False,
        default=lambda self: self.env['decimal.precision'].precision_get('Percentage Analytic'),
    )
