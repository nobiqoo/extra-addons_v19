# -*- coding: utf-8 -*-
from odoo import models


class MrpUnbuild(models.Model):
    _inherit = 'mrp.unbuild'

    def _generate_move_from_existing_move(self, move, factor, location_id, location_dest_id):
        # Reversing a done manufacturing order (mo_id set) creates brand new stock.move
        # records, entirely separate from the original mo.move_raw_ids/move_finished_ids that
        # mrp.production._post_inventory already tags with the work center's analytic
        # distribution. Tag these too, reusing the same order-level computation, so the
        # unbuild's own valuation entries also carry it.
        stock_move = super()._generate_move_from_existing_move(move, factor, location_id, location_dest_id)
        if self.mo_id:
            distribution = self.mo_id._get_workcenters_analytic_distribution()
            if distribution:
                stock_move.inventory_analytic_distribution = distribution
        return stock_move
