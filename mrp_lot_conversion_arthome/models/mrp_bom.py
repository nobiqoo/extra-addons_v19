# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class MrpBom(models.Model):
    _inherit = 'mrp.bom'

    is_lot_conversion = fields.Boolean(
        string='Lot Conversion BoM', copy=True,
        help='When producing a manufacturing order with this BoM, one lot of the finished product is '
             'generated for each lot of the component consumed, with the same quantity (times the '
             'conversion factor). Only for BoMs with a single lot-tracked component and a lot-tracked '
             'finished product.')
    conversion_lot_prefix = fields.Char(
        string='Lot Name Prefix', copy=True,
        help='Optional text added before the name of the origin lot to name the generated lot.')
    conversion_lot_suffix = fields.Char(
        string='Lot Name Suffix', copy=True,
        help='Optional text added after the name of the origin lot to name the generated lot (e.g. -B).')
    conversion_factor = fields.Float(
        string='Conversion Factor', compute='_compute_conversion_factor', digits=(16, 6),
        help='Quantity of the finished product / quantity of the component, both expressed in the '
             'unit of measure of their product.')

    @api.depends('product_qty', 'product_uom_id', 'product_tmpl_id', 'bom_line_ids.product_id',
                 'bom_line_ids.product_qty', 'bom_line_ids.product_uom_id')
    def _compute_conversion_factor(self):
        for bom in self:
            bom.conversion_factor = bom._get_conversion_factor()

    def _get_conversion_component_line(self):
        self.ensure_one()
        return self.bom_line_ids if len(self.bom_line_ids) == 1 else self.env['mrp.bom.line']

    def _get_conversion_factor(self):
        self.ensure_one()
        line = self._get_conversion_component_line()
        if not line or not line.product_id or not self.product_uom_id or not line.product_uom_id:
            return 0.0
        finished_qty = self.product_uom_id._compute_quantity(
            self.product_qty, self.product_tmpl_id.uom_id, round=False)
        component_qty = line.product_uom_id._compute_quantity(
            line.product_qty, line.product_id.uom_id, round=False)
        return finished_qty / component_qty if component_qty else 0.0

    def _get_conversion_lot_name(self, origin_lot_name):
        self.ensure_one()
        return '%s%s%s' % (self.conversion_lot_prefix or '', origin_lot_name, self.conversion_lot_suffix or '')

    @api.constrains('is_lot_conversion', 'type', 'product_id', 'product_tmpl_id', 'bom_line_ids', 'byproduct_ids')
    def _check_lot_conversion_arthome(self):
        for bom in self.filtered('is_lot_conversion'):
            bom._check_lot_conversion_rules_arthome()

    def _check_lot_conversion_rules_arthome(self):
        self.ensure_one()
        if self.type != 'normal':
            raise ValidationError(_('A lot conversion BoM must be of type "Manufacture this product".'))
        if len(self.bom_line_ids) != 1:
            raise ValidationError(_('A lot conversion BoM must have exactly one component.'))
        if self.byproduct_ids:
            raise ValidationError(_('A lot conversion BoM cannot have by-products.'))
        component = self.bom_line_ids.product_id
        finished = self.product_id or self.product_tmpl_id
        if component.tracking != 'lot':
            raise ValidationError(_(
                'The component %(component)s must be tracked by lots to use a lot conversion BoM.',
                component=component.display_name))
        if finished.tracking != 'lot':
            raise ValidationError(_(
                'The finished product %(product)s must be tracked by lots to use a lot conversion BoM.',
                product=finished.display_name))
        if component.product_tmpl_id == self.product_tmpl_id:
            raise ValidationError(_('The component of a lot conversion BoM must be a different product.'))
