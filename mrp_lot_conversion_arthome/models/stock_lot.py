# -*- coding: utf-8 -*-

from odoo import fields, models


class StockLot(models.Model):
    _inherit = 'stock.lot'

    origin_lot_id = fields.Many2one(
        'stock.lot', string='Origin Lot', check_company=True, index='btree_not_null',
        ondelete='restrict', copy=False, readonly=True,
        help='Lot of the converted product this lot was generated from by a lot conversion '
             'manufacturing order.')
    converted_lot_ids = fields.One2many(
        'stock.lot', 'origin_lot_id', string='Converted Lots', readonly=True)

    def _unlink_unused_conversion_lot_arthome(self):
        """Elimina lotes generados por una conversión que quedaron sin movimientos ni existencias."""
        for lot in self:
            has_moves = self.env['stock.move.line'].search_count([('lot_id', '=', lot.id)], limit=1)
            has_quants = self.env['stock.quant'].search_count([('lot_id', '=', lot.id)], limit=1)
            if not has_moves and not has_quants:
                lot.unlink()
