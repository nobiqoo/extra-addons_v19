# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError

class StockMove(models.Model):
    _inherit = "stock.move"

    def _get_internal_transit_location(self, company=None):
        company = company or self.env.company
        return self.env['stock.picking']._get_internal_transit_location(company)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)

        if not self.env.context.get('default_is_internal_transfer'):
            return res

        if 'location_final_id' in fields_list:
            transit = self._get_internal_transit_location()
            if transit:
                res['location_final_id'] = transit.id

        return res

    @api.onchange('product_id')
    def _onchange_product_id_set_location_final(self):
        is_internal = (
            self.env.context.get('default_is_internal_transfer')
            or (self.picking_id and self.picking_id.is_internal_transfer)
        )

        if not is_internal or not self.product_id:
            return

        company = self.picking_id.company_id if self.picking_id else self.env.company
        transit = self._get_internal_transit_location(company)
        if transit:
            self.location_final_id = transit