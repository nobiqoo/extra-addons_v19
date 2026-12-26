# -*- coding: utf-8 -*-

from odoo import fields, models
from odoo.fields import Command


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    def _import_ready_moves(self):
        """Entradas en estado «Listo» (packing list) de una OC que pertenece a una importación."""
        self.ensure_one()
        if not self.company_id.purchase_import_advanced or not self.product_id.is_storable:
            return self.env["stock.move"]
        in_import = self.env["purchase.import"].search_count([
            ("state", "!=", "cancel"),
            "|", ("purchases_ids", "in", self.order_id.ids),
            ("pickings_ids.move_ids.purchase_line_id", "in", self.ids),
        ])
        if not in_import:
            return self.env["stock.move"]
        # Al cargar lotes desde la importación el movimiento queda «confirmed» aunque ya tenga cantidad.
        return self.move_ids.filtered(
            lambda m: (m.state in ("assigned", "partially_available") or (m.state == "confirmed" and m.quantity))
            and m.location_id.usage == "supplier"
            and m.picking_id.state == "assigned"
        )

    def _import_packing_qty(self):
        """Cantidad a facturar con lo recibido más lo que trae la recepción lista, sin repetir lo
        ya facturado."""
        self.ensure_one()
        moves = self._import_ready_moves()
        if not moves:
            return 0.0, moves
        ready = sum(
            m.product_uom._compute_quantity(m.quantity or m.product_uom_qty, self.product_uom_id)
            for m in moves
        )
        billable = self.qty_received + ready - self.qty_invoiced
        return max(billable, 0.0), moves

    def _prepare_account_move_line(self, move=False):
        res = super()._prepare_account_move_line(move=move)
        if move and move.move_type == "in_refund" or self.display_type:
            return res
        qty, moves = self._import_packing_qty()
        if moves and fields.Float.compare(qty, res.get("quantity", 0.0), precision_digits=6) > 0:
            res["quantity"] = qty
            # El saldo se recalcula con la nueva cantidad.
            res.pop("balance", None)
        return res


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    def action_create_invoice(self, attachment_ids=False):
        res = super().action_create_invoice(attachment_ids=attachment_ids)
        bills = self.invoice_ids.filtered(lambda m: m.state == "draft" and m.move_type == "in_invoice")
        bills._set_packing_from_ready_receipts()
        return res
