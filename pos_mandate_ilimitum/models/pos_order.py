# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PosOrder(models.Model):
    _inherit = 'pos.order'

    has_mandate_product = fields.Boolean(
        string='Has Mandate Invoicing Product',
        compute='_compute_has_mandate_product',
        store=True,
        help='At least one order line uses a Mandate Invoicing product: this order '
             'follows the special mandate-invoicing accounting flow instead of the '
             'standard Point of Sale behavior.',
    )

    @api.depends('lines.product_id.mandate_invoicing')
    def _compute_has_mandate_product(self):
        for order in self:
            order.has_mandate_product = any(order.lines.mapped('product_id.mandate_invoicing'))

    @api.model
    def _load_pos_data_fields(self, config):
        params = super()._load_pos_data_fields(config)
        if not params:
            # An empty list means "load every field", and
            # pos.order relies on that natively (no module gives it an explicit
            # field list). Appending here would turn it into "load only these
            # fields" and silently drop everything else. Our field is already
            # included when every field is loaded, so leave it untouched.
            return params
        return params + ['has_mandate_product']

    def _process_saved_order(self, draft):
        if self.has_mandate_product:
            unlinked_lines = self.lines.filtered(
                lambda line: line.product_id.mandate_invoicing and not line.mandate_partner_id
            )
            if unlinked_lines:
                raise UserError(_(
                    'Mandate Invoicing products can only be sold through a Sales '
                    'Order with a Contact/Third Party set on the line. Product(s) '
                    'not linked to one: %s',
                    ', '.join(unlinked_lines.mapped('product_id.display_name')),
                ))
            if not self.to_invoice:
                self.to_invoice = True
        return super()._process_saved_order(draft)

    def _create_invoice(self, move_vals):
        invoice = super()._create_invoice(move_vals)
        pending_lines = invoice.invoice_line_ids.filtered(lambda line: line.display_type == 'product')
        for pos_line in self.lines.filtered('mandate_partner_id'):
            invoice_line = pending_lines.filtered(lambda line: line.product_id == pos_line.product_id)[:1]
            if not invoice_line:
                continue
            # Written after the creation on purpose: the invoice's own partner
            # inverse resets every line to the customer when the move is created.
            invoice_line.partner_id = pos_line.mandate_partner_id
            pending_lines -= invoice_line
        return invoice
