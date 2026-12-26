# -*- coding: utf-8 -*-

from odoo import api, fields, models


class PosOrderLine(models.Model):
    _inherit = 'pos.order.line'

    mandate_partner_id = fields.Many2one(
        comodel_name='res.partner',
        string='Mandate Third Party',
        compute='_compute_mandate_partner_id',
        store=True,
        readonly=True,
        help='Third party used for the mandate invoicing accounting entries at POS '
             'session close: carried over from the originating Sales Order line '
             '(sale.order.line.partner_id), or, for a refund line, from the line '
             'being refunded, since pos_sale clears sale_order_line_id on refunds.',
    )

    @api.depends('sale_order_line_id.partner_id', 'refunded_orderline_id.mandate_partner_id')
    def _compute_mandate_partner_id(self):
        for line in self:
            line.mandate_partner_id = line.sale_order_line_id.partner_id or line.refunded_orderline_id.mandate_partner_id

    @api.model
    def _load_pos_data_fields(self, config):
        params = super()._load_pos_data_fields(config)
        if not params:
            # An empty list means "load every field" don't
            # turn it into "load only what we add". Currently core always returns a real list here.
            return params
        return params + ['mandate_partner_id']
