# -*- coding: utf-8 -*-

from odoo import _, api, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    @api.constrains('quantity', 'purchase_line_id')
    def _constrains_service_acceptance_over_invoicing(self):
        """Draft bills are NOT blocked here: a bill created from an uploaded
        vendor PDF carries the quantities written on that PDF (e.g. the full
        ordered quantity) and must be saved so the user can adjust it to what
        has actually been accepted. The real gate is `account.move._post()`,
        which calls `_check_service_acceptance_over_invoicing()` before the
        bill can be validated. Only lines of already non-draft moves are
        checked on save."""
        self.filtered(lambda line: line.move_id.state != 'draft')._check_service_acceptance_over_invoicing()

    def _check_service_acceptance_over_invoicing(self):
        """Block a vendor bill/refund line for more Service quantity than has
        actually been received through its Service Acceptance(s) so far.

        `purchase.order.line.qty_invoiced` already counts every non-cancelled
        invoice line (draft included, per native `_prepare_qty_invoiced`), so
        it already reflects this very line's own quantity once saved — no
        need to add anything on top, just compare it against qty_received."""
        prec = self.env['decimal.precision'].precision_get('Product Unit of Measure')
        po_lines = self.mapped('purchase_line_id').filtered(lambda l: l.product_id.type == 'service')
        for po_line in po_lines:
            if float_compare(po_line.qty_invoiced, po_line.qty_received, precision_digits=prec) > 0:
                raise ValidationError(_(
                    'Cannot bill "%s": %s already billed but only %s has been received so far. '
                    'Validate the corresponding Service Acceptance before billing more.',
                    po_line.product_id.display_name, po_line.qty_invoiced, po_line.qty_received,
                ))
