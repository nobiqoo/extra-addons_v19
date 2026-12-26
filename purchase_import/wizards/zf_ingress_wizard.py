# -*- coding: utf-8 -*-

from odoo import fields, models


class ImportZfTransferIngressWizard(models.TransientModel):
    """Como el backorder de una recepción: entra lo cargado y el resto sigue en Zona Franca."""

    _name = "import.zf.transfer.ingress.wizard"
    _description = "Confirmar ingreso parcial del traslado"

    transfer_id = fields.Many2one(comodel_name="import.zf.transfer", required=True, ondelete="cascade")
    line_ids = fields.One2many(
        comodel_name="import.zf.transfer.ingress.wizard.line", inverse_name="wizard_id", string="Productos",
    )

    def action_confirm(self):
        self.ensure_one()
        return self.transfer_id.with_context(zf_ingress_confirmed=True).action_ingress()


class ImportZfTransferIngressWizardLine(models.TransientModel):
    _name = "import.zf.transfer.ingress.wizard.line"
    _description = "Producto con ingreso parcial"

    wizard_id = fields.Many2one(comodel_name="import.zf.transfer.ingress.wizard", required=True, ondelete="cascade")
    transfer_line_id = fields.Many2one(comodel_name="import.zf.transfer.line", string="Producto del traslado")
    purchase_id = fields.Many2one(related="transfer_line_id.purchase_id", string="Orden de compra")
    product_id = fields.Many2one(related="transfer_line_id.product_id", string="Producto")
    product_uom_id = fields.Many2one(related="transfer_line_id.product_uom_id", string="UdM")
    qty_transfer = fields.Float(string="En el traslado", digits="Product Unit")
    qty_lots = fields.Float(string="Entra a bodega", digits="Product Unit")
