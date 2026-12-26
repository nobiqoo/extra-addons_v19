# -*- coding: utf-8 -*-
from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    ff_origin = fields.Selection([
        ('replenishment', 'Orden de surtido'),
        ('app', 'App de campo'),
    ], string='Origen de campo', copy=False, readonly=True)
    ff_visit_id = fields.Many2one('ff.visit', string='Visita de campo', copy=False, readonly=True)
    ff_replenishment_id = fields.Many2one(
        'ff.replenishment', string='Orden de surtido', copy=False, readonly=True)

    def action_confirm(self):
        res = super().action_confirm()
        replenishments = self.sudo().ff_replenishment_id.filtered(lambda r: r.state == 'new')
        replenishments.write({'state': 'order_confirmed'})
        return res

    def _action_cancel(self):
        res = super()._action_cancel()
        if not self.env.context.get('ff_skip_replenishment'):
            replenishments = self.sudo().ff_replenishment_id.filtered(lambda r: r.state == 'new')
            replenishments.write({'state': 'discarded'})
        return res
