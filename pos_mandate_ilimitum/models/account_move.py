# -*- coding: utf-8 -*-

from odoo import models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        """Keep the Contact/Third Party of mandate product lines on the invoice.

        Posting forces every invoice line to the invoice's own partner; for
        invoices generated from a mandate POS order, the product lines must
        keep the third party carried over from the Sales Order line, since the
        Patrimonio Autonomo entries reconcile against them per third party.
        """
        third_parties = {}
        for move in self.filtered(lambda m: m.is_invoice() and m.pos_order_ids.filtered('has_mandate_product')):
            for line in move.invoice_line_ids.filtered(
                lambda l: l.display_type == 'product' and l.partner_id != move.commercial_partner_id
            ):
                third_parties[line] = line.partner_id
        posted = super()._post(soft=soft)
        for line, partner in third_parties.items():
            line.partner_id = partner
        return posted
