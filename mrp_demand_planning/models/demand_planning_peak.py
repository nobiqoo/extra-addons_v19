# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class DemandPlanningPeak(models.Model):
    """A peak of demand the planner must decide on: an outlier of the history or an
    order much bigger than usual (candidate to non-recurrent demand)."""
    _name = 'demand.planning.peak'
    _description = 'Pico de demanda'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'state_sequence, date desc, id desc'

    name = fields.Char(compute='_compute_name', store=True)
    kind = fields.Selection(
        [('history', 'Atípico de la historia'), ('order', 'Pedido no recurrente')], 'Tipo', required=True,
        readonly=True)
    item_id = fields.Many2one('demand.planning.item', 'Producto a planear', required=True, index=True,
                              ondelete='cascade', readonly=True)
    company_id = fields.Many2one(related='item_id.company_id', store=True, index=True)
    product_id = fields.Many2one(related='item_id.product_id', store=True)
    warehouse_id = fields.Many2one(related='item_id.warehouse_id', store=True)
    categ_id = fields.Many2one(related='item_id.product_id.categ_id', store=True, string='Categoría')
    history_id = fields.Many2one('demand.planning.history', 'Periodo de historia', index=True,
                                 ondelete='set null', readonly=True)
    date = fields.Date('Periodo', required=True, readonly=True)
    sale_line_id = fields.Many2one('sale.order.line', 'Línea de pedido', readonly=True, index='btree_not_null')
    order_id = fields.Many2one(related='sale_line_id.order_id', store=True, string='Pedido')
    partner_id = fields.Many2one(related='sale_line_id.order_id.partner_id', store=True, string='Cliente')
    user_id = fields.Many2one(related='sale_line_id.order_id.user_id', store=True, string='Vendedor')
    qty = fields.Float('Cantidad', digits='Product Unit', readonly=True,
                       help='Demanda del periodo, o cantidad de la línea de pedido.')
    expected_qty = fields.Float('Demanda habitual', digits='Product Unit', readonly=True,
                                help='Demanda base promedio por periodo del producto.')
    limit_qty = fields.Float('Límite', digits='Product Unit', readonly=True,
                             help='Por encima de este valor el periodo se considera atípico.')
    proposed_qty = fields.Float('Valor propuesto', digits='Product Unit',
                                help='Valor que usará la historia si acepta la propuesta.')
    deviation = fields.Float('Veces la demanda habitual', compute='_compute_deviation', store=True)
    state = fields.Selection(
        [('pending', 'Por revisar'), ('accepted', 'Propuesta aceptada'), ('kept', 'Se conserva'),
         ('edited', 'Valor editado')], 'Estado', default='pending', required=True, tracking=True, index=True)
    state_sequence = fields.Integer(compute='_compute_state_sequence', store=True)
    decision_reason = fields.Char('Motivo de la decisión', tracking=True)
    decided_by = fields.Many2one('res.users', 'Decidido por', readonly=True)
    decided_on = fields.Datetime('Decidido el', readonly=True)

    @api.depends('product_id', 'date', 'kind', 'order_id')
    def _compute_name(self):
        for peak in self:
            origin = peak.order_id.name if peak.kind == 'order' else peak.date
            peak.name = '%s · %s' % (peak.product_id.display_name or '', origin or '')

    @api.depends('qty', 'expected_qty')
    def _compute_deviation(self):
        for peak in self:
            peak.deviation = peak.qty / peak.expected_qty if peak.expected_qty else 0.0

    @api.depends('state')
    def _compute_state_sequence(self):
        for peak in self:
            peak.state_sequence = 0 if peak.state == 'pending' else 1

    def _decide(self, state, reason, qty=None):
        for peak in self:
            vals = {'state': state, 'decision_reason': reason, 'decided_by': self.env.user.id,
                    'decided_on': fields.Datetime.now()}
            if qty is not None:
                vals['proposed_qty'] = qty
            peak.write(vals)
            if peak.kind == 'history' and peak.history_id:
                value = peak.history_id.qty_raw if state == 'kept' else peak.proposed_qty
                peak.history_id._apply_manual(value, reason or dict(self._fields['state'].selection)[state])
            elif peak.kind == 'order':
                peak.item_id._clean_history()
            peak.activity_ids.action_feedback(feedback=reason or '')

    def action_accept(self):
        self._decide('accepted', _('Propuesta aceptada'))

    def action_keep(self):
        self._decide('kept', _('Demanda real: se conserva'))

    def action_open_edit(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Decidir pico'),
            'res_model': 'demand.planning.peak.decide',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_peak_id': self.id, 'default_qty': self.proposed_qty},
        }

    def action_reopen(self):
        self.write({'state': 'pending', 'decided_by': False, 'decided_on': False})
        for peak in self.filtered(lambda p: p.kind == 'history' and p.history_id):
            peak.history_id.action_reset_adjust()

    def _notify_planner(self):
        """Activity for the planner (and for the salesperson of the order)."""
        activity_type = self.env.ref('mail.mail_activity_data_todo', raise_if_not_found=False)
        planners = self.env.ref('mrp_demand_planning.group_demand_planner').all_user_ids.filtered(
            lambda u: u.active and not u.share and u != self.env.ref('base.user_root'))
        for peak in self:
            users = (peak.item_id.planner_id or planners[:1]) | peak.user_id
            for user in users.filtered(lambda u: not u.share):
                peak.activity_schedule(
                    activity_type_id=activity_type.id if activity_type else False,
                    summary=_('Revisar pico de demanda'),
                    note=_('%(product)s: %(qty)s frente a una demanda habitual de %(expected)s.',
                           product=peak.product_id.display_name, qty=round(peak.qty, 2),
                           expected=round(peak.expected_qty, 2)),
                    user_id=user.id)


class DemandPlanningPeakDecide(models.TransientModel):
    _name = 'demand.planning.peak.decide'
    _description = 'Decidir pico de demanda'

    peak_id = fields.Many2one('demand.planning.peak', required=True)
    qty = fields.Float('Valor a usar en la historia', digits='Product Unit', required=True)
    reason = fields.Char('Motivo', required=True)

    def action_apply(self):
        if self.qty < 0:
            raise UserError(_('El valor no puede ser negativo.'))
        self.peak_id._decide('edited', self.reason, qty=self.qty)
        return {'type': 'ir.actions.act_window_close'}
