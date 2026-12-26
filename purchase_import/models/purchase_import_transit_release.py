# -*- coding: utf-8 -*-

from odoo import fields, models


class PurchaseImportTransitRelease(models.Model):
    _name = "purchase.import.transit.release"
    _description = "Liberación de mercancía en tránsito"
    _order = "date, id"

    transit_line_id = fields.Many2one(
        comodel_name="purchase.import.transit.line",
        string="Línea de tránsito",
        required=True,
        index=True,
        ondelete="cascade",
    )
    import_id = fields.Many2one(related="transit_line_id.import_id", store=True)
    line_type = fields.Selection(related="transit_line_id.line_type", store=True)
    company_id = fields.Many2one(related="transit_line_id.company_id", store=True)
    company_currency_id = fields.Many2one(related="company_id.currency_id")
    product_id = fields.Many2one(related="transit_line_id.product_id", store=True)
    purchase_id = fields.Many2one(related="transit_line_id.purchase_id", store=True)

    release_type = fields.Selection(
        selection=[
            ("receipt", "Recepción"),
            ("refund", "Nota crédito"),
            ("cost", "Costo en destino"),
            ("invoice", "Factura"),
            ("return", "Devolución"),
        ],
        string="Origen",
        required=True,
        default="receipt",
    )
    picking_id = fields.Many2one(comodel_name="stock.picking", string="Recepción")
    stock_move_id = fields.Many2one(comodel_name="stock.move", string="Movimiento")
    refund_id = fields.Many2one(comodel_name="account.move", string="Nota crédito")
    invoice_id = fields.Many2one(
        comodel_name="account.move",
        string="Factura",
        help="Factura que cubrió mercancía recibida antes de facturar.",
    )
    landed_cost_id = fields.Many2one(
        comodel_name="stock.landed.cost", string="Costo en destino"
    )
    zf_transfer_id = fields.Many2one(
        comodel_name="import.zf.transfer", string="Traslado", index="btree_not_null"
    )
    date = fields.Date(string="Fecha", required=True)
    quantity = fields.Float(string="Cantidad", digits="Product Unit")
    amount = fields.Monetary(string="Valor", currency_field="company_currency_id")
    move_id = fields.Many2one(comodel_name="account.move", string="Asiento de liberación")
