# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    pos_config_id = fields.Many2one(
        comodel_name='pos.config',
        string='Point of Sale',
        help=(
            'Point of Sale this order should be filtered to when searched for from '
            'the POS "Orders" search (e.g. orders created through the SGFA '
            'integration).'
        ),
    )

    @api.model
    def _load_pos_data_fields(self, config):
        params = super()._load_pos_data_fields(config)
        if not params:
            # An empty list means "load every field"; don't turn it into "load
            # only what we add" (see the same guard in product.product).
            return params
        return params + ['orden_sgfa']

    def action_confirm(self):
        self._check_mandate_products()
        return super().action_confirm()

    def _check_mandate_products(self):
        for order in self:
            product_lines = order.order_line.filtered(
                lambda line: line.product_id and not line.display_type
            )
            mandate_lines = product_lines.filtered(
                lambda line: line.product_id.mandate_invoicing
            )
            if not mandate_lines:
                continue
            other_products = (product_lines - mandate_lines).product_id
            if other_products:
                raise ValidationError(_(
                    'A quotation with mandate products can only contain mandate '
                    'products. The following product(s) are not mandate products: %s',
                    ', '.join(other_products.mapped('display_name')),
                ))
            repeated_products = mandate_lines.product_id.filtered(
                lambda product: len(
                    mandate_lines.filtered(lambda line: line.product_id == product)
                ) > 1
            )
            if repeated_products:
                raise ValidationError(_(
                    'A mandate product cannot be repeated in the same quotation. '
                    'Repeated product(s): %s',
                    ', '.join(repeated_products.mapped('display_name')),
                ))
