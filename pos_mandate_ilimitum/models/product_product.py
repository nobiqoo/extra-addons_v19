# -*- coding: utf-8 -*-

from odoo import api, fields, models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    mandate_invoicing = fields.Boolean(
        related='product_tmpl_id.mandate_invoicing',
        store=True,
        help='Exposes the template-level Mandate Invoicing flag on the variant, so '
             'the POS frontend (which only loads product.product data for order '
             'lines) can react to it directly.',
    )

    @api.model
    def _load_pos_data_fields(self, config):
        params = super()._load_pos_data_fields(config)
        if not params:
            return params
        return params + ['mandate_invoicing']
