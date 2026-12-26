# -*- coding: utf-8 -*-
from odoo import api, fields, models

CONVERTIBLE_MOVE_TYPES = ('out_invoice', 'out_refund', 'in_invoice', 'in_refund')


class AccountMove(models.Model):
    _inherit = 'account.move'

    line_amounts_currency_id = fields.Many2one(
        comodel_name='res.currency',
        string='Line Amounts Currency',
        copy=False,
        help=(
            "Technical field remembering the currency the invoice line amounts are "
            "currently expressed in, so that the next time the invoice currency is "
            "changed the lines can be converted from the right rate."
        ),
    )

    @api.onchange('invoice_line_ids')
    def _onchange_invoice_line_ids_track_currency(self):
        if self.move_type in CONVERTIBLE_MOVE_TYPES:
            self.line_amounts_currency_id = self.currency_id

    @api.onchange('currency_id')
    def _onchange_currency_id_convert_lines(self):
        if getattr(self, 'invoice_merge', False):
            # Merged invoices (account_invoice_merge_currency_ecargo) always
            # use Odoo's plain standard exchange rate, never a conditioned
            # one, and handle their own line conversion. getattr() with a
            # default keeps this a no-op when invoice_merge doesn't exist
            # (account_cargowise_sync not installed), so behaviour here is
            # unchanged for any other installation.
            return
        if self.move_type not in CONVERTIBLE_MOVE_TYPES or self.state != 'draft':
            return

        old_currency = self.line_amounts_currency_id or self._origin.currency_id
        new_currency = self.currency_id
        self.line_amounts_currency_id = new_currency

        if not old_currency or not new_currency or old_currency == new_currency:
            return

        product_lines = self.invoice_line_ids.filtered(lambda line: line.display_type == 'product')
        if not product_lines:
            return

        company = self.company_id or self.env.company
        date = self.invoice_date or fields.Date.context_today(self)
        for line in product_lines:
            line.price_unit = old_currency._convert_conditioned(
                line.price_unit, new_currency, self.partner_id, company, date,
            )

    def _get_conditioned_invoice_currency_rate(self, date=None):
        """Return the exchange rate (TRM) to use for this invoice's accounting rate
        (``invoice_currency_rate``), applying the partner's conditioned adjustment,
        if any, for the given ``date`` (the invoice's own rate date by default).

        Centralizing this here means every entry point that can set
        ``invoice_currency_rate`` (the automatic computation, the "refresh" button
        and the "pick currency date" widget) stays consistent.
        """
        self.ensure_one()
        if (
            getattr(self, 'invoice_merge', False)
            or not self.currency_id
            or self.currency_id == self.company_currency_id
        ):
            # Merged invoices (account_invoice_merge_currency_ecargo) always use
            # Odoo's plain standard exchange rate, never a conditioned one.
            # getattr() with a default keeps this a no-op when invoice_merge
            # doesn't exist (account_cargowise_sync not installed).
            return self.expected_currency_rate
        return self.env['res.currency']._get_conditioned_conversion_rate(
            self.company_currency_id, self.currency_id, self.partner_id,
            self.company_id, date or self._get_invoice_currency_rate_date(),
        )

    @api.depends(
        'currency_id', 'company_currency_id', 'company_id',
        'invoice_date', 'taxable_supply_date', 'partner_id',
    )
    def _compute_invoice_currency_rate(self):
        """Same as the original computation, but applying the partner's conditioned
        exchange rate (TRM) adjustment, if any, so the invoice's accounting rate
        (and, through it, ``current_exchange_rate``) reacts to a change of currency
        or of date exactly like it does natively, only using the conditioned TRM
        instead of the plain standard one.
        """
        for move in self:
            if move.is_invoice(include_receipts=True):
                move.invoice_currency_rate = move._get_conditioned_invoice_currency_rate()

    def refresh_invoice_currency_rate(self):
        """Same as the original "refresh rate" button, but resetting to the
        conditioned rate instead of the plain standard one.
        """
        for move in self:
            move.invoice_currency_rate = move._get_conditioned_invoice_currency_rate()

    def get_currency_rate(self, company_id, to_currency_id, date):
        """Same as the original method backing the "pick currency date" widget next
        to the currency field, but applying the partner's conditioned exchange rate
        (TRM) adjustment, if any, for the picked date.
        """
        company = self.env['res.company'].browse(company_id)
        to_currency = self.env['res.currency'].browse(to_currency_id)
        if (
            getattr(self, 'invoice_merge', False)
            or not to_currency
            or to_currency == company.currency_id
        ):
            return super().get_currency_rate(company_id, to_currency_id, date)
        return self.env['res.currency']._get_conditioned_conversion_rate(
            company.currency_id, to_currency, self.partner_id, company, date,
        )
