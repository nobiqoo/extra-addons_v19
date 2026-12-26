# -*- coding: utf-8 -*-
from odoo import models


class StockQuant(models.Model):
    _name = 'stock.quant'
    _inherit = ['stock.quant', 'analytic.mixin']

    def _get_inventory_fields_write(self):
        # Whitelist used by create()/write() while in inventory mode; without it, setting the
        # Analytic Distribution on a brand new adjustment line (no quant yet for that
        # product/location) is rejected with "Quant's creation is restricted".
        return super()._get_inventory_fields_write() + ['analytic_distribution']

    def move_quants(self, location_dest_id=False, package_dest_id=False, message=False, unpack=False, up_to_parent_packages=False):
        # "Relocate" reorganizes stock that was already counted; it reuses the same
        # is_inventory move mechanism as a real Inventory Adjustment, but it isn't the
        # Ajustes de Inventario flow the mandatory-distribution setting is meant to gate
        # (see stock_move.py's _is_analytic_distribution_required).
        return super(StockQuant, self.with_context(stock_analytic_distribution_skip_required=True)).move_quants(
            location_dest_id=location_dest_id, package_dest_id=package_dest_id, message=message, unpack=unpack,
            up_to_parent_packages=up_to_parent_packages)

    def _get_inventory_move_values(self, qty, location_id, location_dest_id, package_id=False, package_dest_id=False):
        vals = super()._get_inventory_move_values(
            qty, location_id, location_dest_id, package_id=package_id, package_dest_id=package_dest_id)
        if self.analytic_distribution:
            # stock.move uses `inventory_analytic_distribution`, not `analytic_distribution`
            # (see stock_move.py for why); stock.move.line keeps the standard mixin name.
            vals['inventory_analytic_distribution'] = self.analytic_distribution
            for move_line_command in vals.get('move_line_ids', []):
                move_line_command[2]['analytic_distribution'] = self.analytic_distribution
        return vals
