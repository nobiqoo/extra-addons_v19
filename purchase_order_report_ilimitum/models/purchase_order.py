# -*- coding: utf-8 -*-

import re

from odoo import models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    def _get_ilimitum_report_amount_in_words(self):
        """Return the total amount in words, for the Ilimitum PDF report.

        Some currencies (e.g. COP) store their currency_unit_label in the
        singular ("Peso"), unlike others such as USD ("Dollars"), so
        res.currency.amount_to_text() renders it unpluralized regardless of
        the amount (e.g. "Nineteen Thousand Eight Hundred Peso"). Pluralize
        it here for any amount other than one whole unit, without touching
        the shared currency master data.
        """
        self.ensure_one()
        currency = self.currency_id
        text = currency.amount_to_text(self.amount_total)

        unit_label = currency.currency_unit_label
        integral, _sep, _fractional = f"{self.amount_total:.{currency.decimal_places}f}".partition('.')
        if unit_label and not unit_label.endswith('s') and int(integral) != 1:
            text = re.sub(rf'\b{re.escape(unit_label)}\b', unit_label + 's', text)
        return text

    def _get_ilimitum_report_authorized_by(self):
        """Return the user who authorized this order, for the Ilimitum PDF report.

        Odoo core has no "approved by" field. When the purchase_approval module
        is installed, its last approved approval step identifies the approver.
        Otherwise, there is no reliable way to identify a single approver, so
        this returns an empty res.users recordset and the report shows the
        field blank, as required when the order has not been authorized yet.
        """
        self.ensure_one()

        if 'approval_ids' in self._fields:
            approved_steps = self.approval_ids.filtered(lambda a: a.status == 'approved')
            last_step = approved_steps.sorted('sequence', reverse=True)[:1]
            return last_step.write_uid

        return self.env['res.users']
