# -*- coding: utf-8 -*-

from odoo import fields, models

from .purchase_import_type import COST_SCOPE


class ProductTemplate(models.Model):
    _inherit = "product.template"

    import_cost_scope = fields.Selection(
        selection=COST_SCOPE,
        string="Imputación del gasto",
        default="common",
        help="Común del embarque: se reparte entre los traslados sobre la cantidad en Zona Franca "
        "(flete internacional, seguro). Específica del traslado: se carga completa al traslado "
        "parcial que la generó (arancel de la declaración, flete Zona Franca → bodega, "
        "agenciamiento del trámite, bodegaje del lote).",
    )
