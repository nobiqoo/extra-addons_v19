# -*- coding: utf-8 -*-
import math

from odoo import api, fields, models
from odoo.fields import Domain


class MrpProductForecast(models.Model):
    _inherit = 'mrp.product.forecast'

    demand_planning_forecast_id = fields.Many2one(
        'demand.planning.forecast', 'Pronóstico de la planeación', index='btree_not_null', ondelete='set null',
        readonly=True, help='Periodo del plan de demanda que escribió este pronóstico.')


class MrpProductionSchedule(models.Model):
    _inherit = 'mrp.production.schedule'

    @api.depends('product_id', 'warehouse_id')
    def _compute_display_name(self):
        for schedule in self:
            schedule.display_name = '%s @ %s' % (schedule.product_id.display_name or '', schedule.warehouse_id.name or '')

    def _get_replenish_qty(self, after_forecast_qty):
        """Round the quantity to replenish up to the multiple of the product, as the
        replenishment rules do with their packaging."""
        qty = super()._get_replenish_qty(after_forecast_qty)
        multiple = self.product_id.product_tmpl_id.dp_replenish_multiple
        if qty > 0 and multiple > 0:
            qty = math.ceil(round(qty / multiple, 6)) * multiple
        return qty

    def _get_incoming_qty(self, date_range):
        """Odoo ignores the receptions and productions whose planned date already passed but
        that did not arrive: it then asks to buy again what is on its way. Count them as
        incoming in the first period."""
        incoming_qty, incoming_qty_done = super()._get_incoming_qty(date_range)
        schedules = self.filtered(lambda s: s.company_id.dp_mps_late_incoming)
        if not schedules or not date_range:
            return incoming_qty, incoming_qty_done
        first = date_range[0]
        domain = Domain(schedules._get_moves_domain(first[0], first[0], 'incoming')) & Domain(
            'state', 'not in', ('done', 'cancel', 'draft'))
        for move, date in schedules._get_moves_and_date(domain):
            if date < first[0]:
                incoming_qty[first, move.product_id, move.location_dest_id.warehouse_id] += move.product_qty
        return incoming_qty, incoming_qty_done

    def _dp_late_incoming_moves(self):
        """Pending incoming moves of the product in the warehouse whose date already passed."""
        self.ensure_one()
        return self.env['stock.move'].search([
            ('product_id', '=', self.product_id.id), ('state', 'not in', ('done', 'cancel', 'draft')),
            ('location_dest_id', 'child_of', self.warehouse_id.view_location_id.id),
            ('location_id.usage', 'in', ('supplier', 'production', 'transit')),
            ('date', '<', fields.Datetime.now().replace(hour=0, minute=0, second=0)),
        ])


class StockRule(models.Model):
    _inherit = 'stock.rule'

    def _should_auto_confirm_procurement_mo(self, p):
        # Manufacturing orders launched from the MPS stay as drafts for the planner
        if p.origin == 'MPS' and p.company_id.dp_mps_mo_draft:
            return False
        return super()._should_auto_confirm_procurement_mo(p)


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    dp_replenish_multiple = fields.Float(
        'Múltiplo de reabastecimiento', digits='Product Unit',
        help='El MPS, la simulación y el mín/máx redondean hacia arriba la cantidad a reabastecer a este múltiplo '
             '(p. ej. 12 si se compra por cajas de 12). Cero: sin redondeo.')
