# -*- coding: utf-8 -*-
from odoo import _, fields, models

from .demand_planning_minmax_change import OVERRIDE_SUMMARY


class StockWarehouseOrderpoint(models.Model):
    """Native replenishment rule, with the trace of the plan that set its min/max."""
    _inherit = 'stock.warehouse.orderpoint'

    dp_item_id = fields.Many2one('demand.planning.item', 'Planeación', readonly=True, index='btree_not_null',
                                 ondelete='set null', copy=False)
    dp_run_id = fields.Many2one('demand.planning.run', 'Plan que la fijó', readonly=True, ondelete='set null',
                                copy=False)
    dp_min_planned = fields.Float('Mínimo del plan', digits='Product Unit', readonly=True, copy=False)
    dp_max_planned = fields.Float('Máximo del plan', digits='Product Unit', readonly=True, copy=False)
    dp_safety_stock = fields.Float('Stock de seguridad', digits='Product Unit', readonly=True, copy=False)
    dp_demand_lt = fields.Float('Demanda en el lead time', digits='Product Unit', readonly=True, copy=False,
                                help='Pronóstico desde hoy hasta que llegaría un pedido lanzado hoy.')
    dp_lead_time = fields.Float('Lead time del plan (días)', digits=(16, 1), readonly=True, copy=False)
    dp_calculation = fields.Text('Cálculo del plan', readonly=True, copy=False)
    dp_updated_on = fields.Datetime('Actualizada por el plan', readonly=True, copy=False)
    dp_manual_override = fields.Boolean(
        'Modificada a mano', readonly=True, copy=False, index=True,
        help='Alguien cambió el mínimo o el máximo que fijó el plan. El recálculo diario no la toca hasta la '
             'próxima publicación del plan o hasta restablecerla.')

    dp_suggested_min = fields.Float('Mínimo sugerido', digits='Product Unit', compute='_compute_dp_suggestion')
    dp_suggested_max = fields.Float('Máximo sugerido', digits='Product Unit', compute='_compute_dp_suggestion')
    dp_suggestion_id = fields.Many2one('demand.planning.minmax.change', compute='_compute_dp_suggestion')

    def _compute_dp_suggestion(self):
        pending = self.env['demand.planning.minmax.change'].search(
            [('orderpoint_id', 'in', self.ids), ('state', '=', 'suggested')], order='id desc')
        by_orderpoint = {}
        for change in pending:
            by_orderpoint.setdefault(change.orderpoint_id.id, change)
        for orderpoint in self:
            change = by_orderpoint.get(orderpoint.id)
            orderpoint.dp_suggestion_id = change
            orderpoint.dp_suggested_min = change.new_min if change else 0.0
            orderpoint.dp_suggested_max = change.new_max if change else 0.0

    def action_dp_accept_suggestion(self):
        self.dp_suggestion_id.action_accept()
        return True

    def write(self, vals):
        if self.env.context.get('demand_planning_system') or not (
                {'product_min_qty', 'product_max_qty'} & set(vals)):
            return super().write(vals)
        planned = self.filtered('dp_item_id')
        before = {op.id: (op.product_min_qty, op.product_max_qty) for op in planned}
        result = super().write(vals)
        for orderpoint in planned:
            current = (orderpoint.product_min_qty, orderpoint.product_max_qty)
            if current == before[orderpoint.id]:
                continue
            override = current != (orderpoint.dp_min_planned, orderpoint.dp_max_planned)
            if override == orderpoint.dp_manual_override:
                continue
            orderpoint.with_context(demand_planning_system=True).dp_manual_override = override
            if override:
                orderpoint._dp_notify_override(*before[orderpoint.id])
        return result

    def _dp_notify_override(self, old_min, old_max):
        self.ensure_one()
        item = self.dp_item_id
        body = _(
            '%(user)s cambió a mano la regla de reabastecimiento: mínimo %(old_min)s → %(min)s, máximo %(old_max)s → '
            '%(max)s. El plan había calculado mínimo %(pmin)s y máximo %(pmax)s. El recálculo diario no la tocará '
            'hasta la próxima publicación o hasta restablecerla.',
            user=self.env.user.name, old_min=old_min, min=self.product_min_qty, old_max=old_max,
            max=self.product_max_qty, pmin=self.dp_min_planned, pmax=self.dp_max_planned)
        item.message_post(body=body)
        planner = item.planner_id or self.env.ref('mrp_demand_planning.group_demand_planner').all_user_ids.filtered(
            lambda u: u.active and not u.share and u != self.env.ref('base.user_root'))[:1]
        if planner and planner != self.env.user:
            item.sudo().activity_schedule(
                'mail.mail_activity_data_todo', user_id=planner.id,
                summary=OVERRIDE_SUMMARY, note=body)

    def action_dp_restore(self):
        """Back to the min/max of the plan."""
        for orderpoint in self.filtered('dp_item_id'):
            orderpoint.with_context(demand_planning_system=True).write({
                'product_min_qty': orderpoint.dp_min_planned,
                'product_max_qty': orderpoint.dp_max_planned,
                'dp_manual_override': False,
            })
            orderpoint.dp_item_id.message_post(body=_(
                '%s restableció la regla de reabastecimiento al cálculo del plan.', self.env.user.name))
            orderpoint.dp_item_id.activity_ids.filtered(
                lambda a: a.summary == OVERRIDE_SUMMARY).action_feedback(
                feedback=_('Regla restablecida al cálculo del plan.'))
        return True

    def action_dp_open_item(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'demand.planning.item',
            'res_id': self.dp_item_id.id,
            'view_mode': 'form',
        }
