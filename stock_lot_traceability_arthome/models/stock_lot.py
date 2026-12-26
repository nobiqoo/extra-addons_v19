# -*- coding: utf-8 -*-

from markupsafe import Markup

from odoo import api, fields, models
from odoo.tools import SQL, html2plaintext


class StockLot(models.Model):
    _inherit = 'stock.lot'

    note_plain = fields.Text(
        string='Traceability Note',
        compute='_compute_note_plain',
        inverse='_inverse_note_plain',
        store=True,
        tracking=True,
    )
    purchase_import_ids = fields.Many2many(
        'purchase.import',
        'stock_lot_purchase_import_rel',
        'lot_id',
        'purchase_import_id',
        string='Imports',
        readonly=True,
        copy=False,
        bypass_search_access=True,
        help='Imports through which this lot/serial number was received.',
    )
    purchase_import_names = fields.Char(
        string='Import Number',
        compute='_compute_purchase_import_names',
        store=True,
        index='trigram',
        readonly=True,
    )
    origin_move_reference = fields.Char(
        string='Origin Move',
        compute='_compute_origin_move_reference',
        store=True,
        index='trigram',
        readonly=True,
        help='Reference of the first validated move of this lot/serial number, '
             'with its import number when it was received through an import.',
    )
    product_last_lot_id = fields.Many2one(
        related='product_id.last_lot_id',
        string='Last Lot of Product',
    )
    product_last_lot_origin = fields.Char(
        related='product_id.last_lot_id.origin_move_reference',
        string='Last Lot Origin Move',
    )

    @api.model_create_multi
    def create(self, vals_list):
        lots = super().create(vals_list)
        lots.product_id.sudo()._mark_last_lot_to_compute()
        return lots

    def write(self, vals):
        products = self.product_id if 'product_id' in vals else self.env['product.product']
        res = super().write(vals)
        if products:
            (products | self.product_id).sudo()._mark_last_lot_to_compute()
        return res

    def unlink(self):
        products = self.product_id
        res = super().unlink()
        products.exists().sudo()._mark_last_lot_to_compute()
        return res

    def _compute_origin_move_reference(self):
        lot_ids = [lot_id for lot_id in self.ids if lot_id]
        references = {}
        if lot_ids:
            self.env['stock.move.line'].flush_model(['lot_id', 'state', 'date', 'move_id'])
            self.env['stock.move'].flush_model(['reference', 'purchase_import_id'])
            rows = self.env.execute_query(SQL(
                """
                SELECT DISTINCT ON (sml.lot_id) sml.lot_id, sm.reference, pi.name
                  FROM stock_move_line sml
                  JOIN stock_move sm ON sm.id = sml.move_id
             LEFT JOIN purchase_import pi ON pi.id = sm.purchase_import_id
                 WHERE sml.state = 'done' AND sml.lot_id = ANY(%s)
              ORDER BY sml.lot_id, sml.date, sml.id
                """,
                lot_ids,
            ))
            for lot_id, reference, import_name in rows:
                if import_name:
                    reference = '%s (%s)' % (reference, import_name) if reference else import_name
                references[lot_id] = reference or False
        for lot in self:
            lot.origin_move_reference = references.get(lot.id, False)

    def _mark_origin_move_to_compute(self):
        lots = self.filtered(lambda lot: not lot.origin_move_reference)
        if lots:
            self.env.add_to_compute(self._fields['origin_move_reference'], lots)

    @api.depends('purchase_import_ids.name')
    def _compute_purchase_import_names(self):
        for lot in self.sudo():
            lot.purchase_import_names = ', '.join(lot.purchase_import_ids.sorted('id').mapped('name')) or False

    @api.depends('note')
    def _compute_note_plain(self):
        for lot in self:
            lot.note_plain = html2plaintext(lot.note) if lot.note else False

    def _inverse_note_plain(self):
        for lot in self:
            lot.note = Markup('<p>%s</p>') % lot.note_plain if lot.note_plain else False
