# -*- coding: utf-8 -*-
from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    qty_reserved = fields.Float(
        string="Cantidad reservada", compute='_compute_qty_reserved', digits='Product Unit',
        help="Cantidad reservada en alistamientos o entregas pendientes, en la unidad de la línea.")

    def _get_reserved_moves(self):
        # Alistamiento y entrega: en 2 pasos lo alistado pasa a la entrega, así que no se cuenta dos veces
        return self.move_ids.filtered(
            lambda m: m.state in ('assigned', 'partially_available')
            and m.picking_code in ('outgoing', 'internal')
            and not m.origin_returned_move_id
        )

    @api.depends('move_ids.state', 'move_ids.quantity')
    def _compute_qty_reserved(self):
        for line in self:
            line.qty_reserved = sum(
                move.product_uom._compute_quantity(move.quantity, line.product_uom_id)
                for move in line._get_reserved_moves()
            )
