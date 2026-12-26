# -*- coding: utf-8 -*-
from odoo import fields, models

from .demand_planning_item import period_start


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_confirm(self):
        result = super().action_confirm()
        self._demand_planning_detect_peaks()
        return result

    def _demand_planning_detect_peaks(self):
        """A line much bigger than the usual demand is a candidate to non-recurrent demand:
        the planner decides before it inflates the average and the safety stock."""
        lines = self.order_line.filtered(lambda l: l.product_id.is_storable and l.product_uom_qty > 0)
        if not lines:
            return
        Item = self.env['demand.planning.item'].sudo()
        items = Item.search([('product_id', 'in', lines.product_id.ids), ('profile_id', '!=', False),
                             ('demand_mean', '>', 0)])
        if not items:
            return
        by_key = {(i.product_id.id, i.warehouse_id.id): i for i in items}
        vals_list = []
        for line in lines:
            item = by_key.get((line.product_id.id, line.order_id.warehouse_id.id))
            if not item:
                continue
            qty = line.product_uom_id._compute_quantity(line.product_uom_qty, line.product_id.uom_id)
            if qty <= item.profile_id.order_peak_factor * item.demand_mean:
                continue
            vals_list.append({
                'kind': 'order', 'item_id': item.id, 'sale_line_id': line.id,
                'date': period_start(fields.Date.to_date(line.order_id.date_order), item.profile_id.period),
                'qty': qty, 'expected_qty': item.demand_mean,
                'limit_qty': item.profile_id.order_peak_factor * item.demand_mean,
                'proposed_qty': item.demand_mean,
            })
        if vals_list:
            self.env['demand.planning.peak'].sudo().create(vals_list)._notify_planner()
