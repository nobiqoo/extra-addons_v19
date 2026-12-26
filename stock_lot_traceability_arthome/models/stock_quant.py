# -*- coding: utf-8 -*-

from odoo import api, fields, models


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    lot_note = fields.Text(
        string='Traceability Note',
        related='lot_id.note_plain',
        readonly=False,
    )
    lot_purchase_import_names = fields.Char(
        string='Import Number',
        related='lot_id.purchase_import_names',
    )
    lot_origin_move_reference = fields.Char(
        string='Origin Move',
        related='lot_id.origin_move_reference',
    )
    product_last_lot_id = fields.Many2one(
        related='product_id.last_lot_id',
        string='Last Lot of Product',
    )
    product_last_lot_origin = fields.Char(
        related='product_id.last_lot_id.origin_move_reference',
        string='Last Lot Origin Move',
    )

    @api.model
    def _get_inventory_fields_write(self):
        # Permite registrar el comentario del lote desde Inventario fisico.
        return super()._get_inventory_fields_write() + ['lot_note']
