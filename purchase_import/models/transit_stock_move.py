# -*- coding: utf-8 -*-

from odoo import models


class StockMove(models.Model):
    _inherit = "stock.move"

    def _action_done(self, cancel_backorder=False):
        moves = super()._action_done(cancel_backorder=cancel_backorder)
        transit = moves.filtered(lambda m: m.company_id.purchase_import_advanced)
        if transit:
            self.env["purchase.import.transit.service"].sudo().release_receipts(transit)
        return moves
