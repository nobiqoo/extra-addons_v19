from odoo import models, fields, api

class AccountMove(models.Model):
    _inherit = 'account.move'

    seller_id = fields.Many2one('sale.seller', string="Seller")

    @api.model_create_multi
    def create(self, vals_list):
        """Copiar el seller_id desde la orden de venta si la factura está ligada a un pedido."""
        moves = super().create(vals_list)
        for move in moves:
            if move.invoice_origin:
                sale_order = self.env['sale.order'].search(
                    [('name', '=', move.invoice_origin)], limit=1
                )
                if sale_order:
                    move.seller_id = sale_order.seller_id.id
        return moves

