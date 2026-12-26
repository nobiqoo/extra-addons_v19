# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    stock_analytic_distribution_enabled = fields.Boolean(
        related='company_id.stock_analytic_distribution_enabled',
        readonly=False,
    )
    stock_analytic_distribution_required = fields.Boolean(
        related='company_id.stock_analytic_distribution_required',
        readonly=False,
    )
