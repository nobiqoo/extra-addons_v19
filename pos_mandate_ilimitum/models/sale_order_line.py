# -*- coding: utf-8 -*-

from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Contact/Third Party',
        help=(
            'Third party associated with this order line. Used for the mandate '
            'invoicing accounting entries, where the credit accounting entry must '
            'identify the third party tied to each product/service rather than the '
            'order\'s customer.'
        ),
    )
