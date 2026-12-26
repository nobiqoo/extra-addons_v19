# -*- coding: utf-8 -*-
from odoo import api, fields, models

# Same set account_move_currency_conversion treats as "invoices" for
# currency-conversion purposes (as opposed to miscellaneous journal entries
# and other account.move.line uses where an "original price" has no
# business meaning).
INVOICE_MOVE_TYPES = ('out_invoice', 'out_refund', 'in_invoice', 'in_refund')


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    @api.model_create_multi
    def create(self, vals_list):
        """Stamp every new invoice product line with its own currency/price
        as the origin, regardless of how the invoice was created (manually,
        CargoWise sync, from a purchase/sale order...), so the original
        amount stays available for reference once the invoice's currency is
        later changed.

        Only applies to invoice lines (see INVOICE_MOVE_TYPES); other
        account.move.line uses (miscellaneous journal entries, etc.) are
        left untouched. Also skipped when origin_currency_id is already
        explicitly given in vals, so this never overwrites the source
        invoice's original amount/currency that a currency merge
        intentionally sets on the newly created merged line (see
        `_prepare_merge_invoice_line_vals_ecargo`).
        """
        lines = super().create(vals_list)
        for line, vals in zip(lines, vals_list):
            if (line.display_type == 'product'
                    and line.move_id.move_type in INVOICE_MOVE_TYPES
                    and not vals.get('origin_currency_id')):
                line.origin_currency_id = line.currency_id
                line.origin_price_unit = line.price_unit
        return lines

    origin_move_id = fields.Many2one(
        comodel_name='account.move',
        string='Origin Invoice',
        copy=False,
        help="Draft invoice this line came from when it was merged into "
             "another one.",
    )
    origin_currency_id = fields.Many2one(
        comodel_name='res.currency',
        string='Original Currency',
        copy=False,
        help="Currency this line was originally expressed in, before being "
             "merged. Kept so the line can always be re-converted from its "
             "original amount instead of from a previously converted one.",
    )
    origin_price_unit = fields.Monetary(
        string='Original Unit Price',
        currency_field='origin_currency_id',
        copy=False,
        help="Unit price in the original currency, as it was on the source "
             "invoice. Never modified after the merge, so it can always be "
             "used as the base for a new currency conversion.",
    )
    origin_exchange_rate = fields.Float(
        string='Applied Exchange Rate',
        digits=(16, 6),
        copy=False,
        help="Standard Odoo exchange rate last used to convert this line "
             "from its original currency to the invoice currency.",
    )
