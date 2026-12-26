# -*- coding: utf-8 -*-

from odoo import api, fields, models

from .purchase_import_type import COST_SCOPE, TRANSIT_POLICY

TRANSIT_LINE_STATE = [
    ("transit", "En tránsito"),
    ("partial", "Parcial"),
    ("released", "Liberada"),
    ("cancel", "Anulada"),
]


class PurchaseImportTransitLine(models.Model):
    _name = "purchase.import.transit.line"
    _description = "Línea de mercancía en tránsito"
    _order = "invoice_date, id"
    _check_company_auto = True

    import_id = fields.Many2one(
        comodel_name="purchase.import",
        string="Importación",
        required=True,
        index=True,
        ondelete="restrict",
    )
    import_type_id = fields.Many2one(
        comodel_name="purchase.import.type",
        string="Tipo de importación",
        required=True,
        ondelete="restrict",
    )
    company_id = fields.Many2one(comodel_name="res.company", required=True)
    company_currency_id = fields.Many2one(related="company_id.currency_id")
    line_type = fields.Selection(
        selection=[
            ("goods", "Mercancía"),
            ("received", "Recibido sin factura"),
            ("cost", "Gasto de importación"),
        ],
        string="Tipo",
        required=True,
        default="goods",
    )
    cost_type = fields.Selection(
        selection=[
            ("insurance", "Seguro"),
            ("freight", "Flete"),
            ("tariff", "Arancel"),
            ("expense", "Gasto"),
            ("tax", "Impuestos (IVA no descontable)"),
        ],
        string="Tipo de gasto",
    )

    cost_scope = fields.Selection(
        selection=COST_SCOPE,
        string="Imputación",
        help="Común: se reparte entre los traslados sobre la cantidad en Zona Franca. Específica: "
        "se carga completa al traslado parcial indicado.",
    )
    zf_transfer_id = fields.Many2one(
        comodel_name="import.zf.transfer",
        string="Traslado",
        index="btree_not_null",
        help="Traslado parcial desde Zona Franca al que se carga completo un gasto específico.",
    )
    purchase_id = fields.Many2one(
        comodel_name="purchase.order", string="Orden de compra", index=True
    )
    purchase_line_id = fields.Many2one(
        comodel_name="purchase.order.line", string="Línea de OC", index=True
    )
    invoice_id = fields.Many2one(
        comodel_name="account.move", string="Factura", index=True
    )
    picking_id = fields.Many2one(
        comodel_name="stock.picking",
        string="Recepción",
        help="Recepción que originó la línea cuando la mercancía llegó antes que su factura, o "
        "retiro al que se carga un gasto específico.",
    )
    stock_move_id = fields.Many2one(comodel_name="stock.move", string="Movimiento")
    invoice_line_id = fields.Many2one(
        comodel_name="account.move.line", string="Línea de factura"
    )
    invoice_date = fields.Date(string="Fecha de factura")
    date = fields.Date(string="Fecha contable", help="Fecha contable de la factura.")
    partner_id = fields.Many2one(comodel_name="res.partner", string="Proveedor")

    product_id = fields.Many2one(comodel_name="product.product", string="Producto")
    product_uom_id = fields.Many2one(comodel_name="uom.uom", string="UdM")

    quantity = fields.Float(string="Cantidad en tránsito", digits="Product Unit")
    price_unit = fields.Monetary(
        string="Valor unitario histórico",
        currency_field="company_currency_id",
        help="Saldo de la línea de factura en la cuenta de valoración / cantidad facturada.",
    )
    amount = fields.Monetary(
        string="Valor reconocido", currency_field="company_currency_id"
    )

    release_ids = fields.One2many(
        comodel_name="purchase.import.transit.release",
        inverse_name="transit_line_id",
        string="Liberaciones",
    )
    qty_released = fields.Float(
        string="Cantidad liberada",
        digits="Product Unit",
        compute="_compute_released",
        store=True,
    )
    amount_released = fields.Monetary(
        string="Valor liberado",
        currency_field="company_currency_id",
        compute="_compute_released",
        store=True,
    )
    qty_pending = fields.Float(
        string="Cantidad pendiente",
        digits="Product Unit",
        compute="_compute_released",
        store=True,
    )
    amount_pending = fields.Monetary(
        string="Saldo",
        currency_field="company_currency_id",
        compute="_compute_released",
        store=True,
    )

    cancelled = fields.Boolean(copy=False)
    cancel_date = fields.Date(string="Fecha de anulación", copy=False)
    state = fields.Selection(
        selection=TRANSIT_LINE_STATE,
        string="Estado",
        compute="_compute_state",
        store=True,
    )

    # Configuración con la que se creó: los cambios posteriores del tipo no la alteran.
    policy = fields.Selection(selection=TRANSIT_POLICY, string="Política", required=True)
    transit_account_id = fields.Many2one(
        comodel_name="account.account", string="Cuenta de tránsito"
    )
    valuation_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Cuenta de valoración",
        help="Cuenta de inventario que la factura afectó y a la que vuelve la mercancía.",
    )
    journal_id = fields.Many2one(comodel_name="account.journal", string="Diario")
    move_id = fields.Many2one(comodel_name="account.move", string="Asiento de tránsito")
    move_line_id = fields.Many2one(
        comodel_name="account.move.line", string="Apunte de tránsito"
    )

    @api.depends("quantity", "amount", "release_ids.quantity", "release_ids.amount")
    def _compute_released(self):
        for line in self:
            line.qty_released = sum(line.release_ids.mapped("quantity"))
            line.amount_released = sum(line.release_ids.mapped("amount"))
            line.qty_pending = line.quantity - line.qty_released
            line.amount_pending = line.amount - line.amount_released

    @api.depends("cancelled", "amount_pending", "amount_released")
    def _compute_state(self):
        for line in self:
            currency = line.company_currency_id
            if line.cancelled:
                line.state = "cancel"
            elif currency.is_zero(line.amount_pending):
                line.state = "released"
            elif not currency.is_zero(line.amount_released):
                line.state = "partial"
            else:
                line.state = "transit"

    @api.depends("import_id", "purchase_id", "product_id", "invoice_id")
    def _compute_display_name(self):
        for line in self:
            parts = [line.import_id.name, line.purchase_id.name, line.product_id.display_name]
            line.display_name = " · ".join(p for p in parts if p) or line.invoice_id.name or line.picking_id.name

    def action_open_releases(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.display_name,
            "res_model": "purchase.import.transit.release",
            "view_mode": "list,form",
            "domain": [("transit_line_id", "=", self.id)],
        }

    def action_open_move(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "res_model": "account.move",
            "view_mode": "form",
            "res_id": self.move_id.id,
        }
