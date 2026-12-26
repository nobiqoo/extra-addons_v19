# -*- coding: utf-8 -*-

from odoo import api, fields, models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    last_lot_id = fields.Many2one(
        'stock.lot',
        string='Last Lot',
        compute='_compute_last_lot_id',
        store=True,
        readonly=True,
        index='btree_not_null',
        help='Most recently created lot/serial number of this product.',
    )
    last_lot_origin = fields.Char(
        related='last_lot_id.origin_move_reference',
        string='Last Lot Origin Move',
    )

    def _compute_last_lot_id(self):
        product_ids = [product_id for product_id in self.ids if product_id]
        last_lots = {}
        if product_ids:
            last_lots = dict(self.env['stock.lot'].sudo()._read_group(
                [('product_id', 'in', product_ids)], ['product_id'], ['id:max'],
            ))
        for product in self:
            product.last_lot_id = last_lots.get(product._origin, False)

    def _mark_last_lot_to_compute(self):
        """Programa el recálculo del último lote solo para los productos indicados."""
        if self:
            self.env.add_to_compute(self._fields['last_lot_id'], self)

    def action_open_last_lot(self):
        """Abre el formulario del último lote del producto."""
        self.ensure_one()
        return self.last_lot_id.get_formview_action()


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    last_lot_id = fields.Many2one(
        'stock.lot',
        string='Last Lot',
        compute='_compute_last_lot_id',
        help='Most recently created lot/serial number among the variants of this product.',
    )

    @api.depends('product_variant_ids.last_lot_id')
    def _compute_last_lot_id(self):
        for template in self:
            lots = template.product_variant_ids.last_lot_id
            template.last_lot_id = max(lots, key=lambda lot: lot.id) if lots else False

    def action_open_last_lot(self):
        """Abre el formulario del último lote de la plantilla."""
        self.ensure_one()
        return self.last_lot_id.get_formview_action()
