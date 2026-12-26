# -*- coding: utf-8 -*-
from odoo import fields, models


class StockPickingType(models.Model):
    _inherit = 'stock.picking.type'

    analytic_distribution_required = fields.Selection(
        selection=[
            ('company', 'As defined by the company'),
            ('required', 'Required'),
            ('optional', 'Optional'),
        ],
        string='Analytic Distribution',
        default='company',
        help='Only applies to Internal Transfers. Overrides the company-wide setting to '
             'decide whether an analytic distribution must be set on the moves of this '
             'operation type before they can be validated.',
    )
