# -*- coding: utf-8 -*-

from odoo import fields, models


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    mandate_invoicing = fields.Boolean(
        string='Mandate Invoicing',
        help=(
            'When enabled, this product follows the special mandate-invoicing flow '
            'in the Point of Sale (PIN collection, mandate e-invoice and the '
            'associated Patrimonio Autonomo accounting entries at session close) '
            'instead of the standard Odoo POS behavior. A quotation or sales order '
            'with a mandate product can only contain mandate products, and none of '
            'them can be repeated.'
        ),
    )
