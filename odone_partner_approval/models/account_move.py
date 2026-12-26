# -*- coding: utf-8 -*-
from odoo import _, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        for move in self.filtered(lambda m: m.partner_id and m.is_invoice(include_receipts=True)):
            scope = 'sale' if move.is_sale_document(include_receipts=True) else 'purchase'
            move.partner_id._check_partner_approved(scope, _('la factura %s', move.name or move.display_name))
        return super()._post(soft=soft)
