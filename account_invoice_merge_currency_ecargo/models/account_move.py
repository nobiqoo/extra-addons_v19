# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class AccountMove(models.Model):
    _inherit = 'account.move'

    def action_merge_invoice_cw(self):
        """Merge two or more draft CargoWise invoices, possibly expressed in
        different currencies, into a single draft invoice.

        Completely overrides account_cargowise_sync's method instead of
        extending it, so that module (shared with other clients) is never
        modified. Unlike the base behaviour, this always opens a wizard so
        the user can choose the currency of the merged invoice, even when
        all the selected invoices already share the same currency.
        """
        if len(self) < 2:
            raise ValidationError(_(
                'You must select at least two invoices to merge.'))

        self._validate_merge_invoice_cw()

        return {
            'type': 'ir.actions.act_window',
            'name': _('Merge Invoices - Select Currency'),
            'res_model': 'account.invoice.merge.currency.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_move_ids': self.ids},
        }

    def _validate_merge_invoice_cw(self):
        """Validate that the selected invoices can be merged.

        Reimplements account_cargowise_sync's validation instead of calling
        it, dropping only the "same currency" rule. Kept as a full copy (and
        not a call to super()) so account_cargowise_sync, used by other
        clients, does not need to change at all for this feature. If that
        module's validation rules change in the future, this copy will need
        to be updated manually to match.
        """
        inv_not_draft = self.filtered(lambda i: i.state != 'draft')
        if inv_not_draft:
            raise ValidationError(_(
                'Only invoices in draft state can be merged.\n\n%s'
            ) % '\n'.join([
                _('Invoice Id: %s / CW Code: %s is in state %s') % (
                    rec.id, rec.code_cw or 'N/A', rec.state)
                for rec in inv_not_draft
            ]))

        inv_not_cw = self.filtered(lambda i: not i.code_cw)
        if inv_not_cw:
            raise ValidationError(_(
                'Only invoices sent from CargoWise can be merged.\n\n%s'
            ) % '\n'.join([
                _('Invoice Id: %s is not an invoice sent from CargoWise.')
                % rec.id for rec in inv_not_cw
            ]))

        if len(self.company_id) > 1:
            raise ValidationError(_(
                'Only invoices from the same company can be merged.'))

        if len(self.partner_id) > 1:
            raise ValidationError(_(
                'Only invoices from the same %s can be merged.'
            ) % (self[0].move_type in ('out_invoice', 'out_refund')
                 and _('customer') or _('vendor')))

        if len(set(self.mapped('move_type'))) > 1:
            raise ValidationError(_(
                'Only invoices of the same document type can be merged.'))

        if len(self.journal_id) > 1:
            raise ValidationError(_(
                'Only invoices from the same journal can be merged.'))

    def _merge_invoices_ecargo(self, target_currency):
        """Merge ``self`` (draft CargoWise invoices, possibly in different
        currencies) into a single draft invoice expressed in
        ``target_currency``.

        Reuses account_cargowise_sync's field-joining helpers
        (_join_field_values/_join_field_datetime) and CargoWise reference
        data building; only the invoice line construction changes, to
        support converting amounts across currencies.
        """
        company = self[0].company_id or self.env.company
        date = max(self.mapped('invoice_date')) if self.mapped(
            'invoice_date') else fields.Date.context_today(self)

        lines = []
        ref_data = []
        for record in self:
            for line in record.invoice_line_ids.filtered(
                    lambda l: l.display_type == 'product'):
                lines.append((0, 0, self._prepare_merge_invoice_line_vals_ecargo(
                    line, target_currency, company, date)))
            ref_data.append((0, 0, {
                'code_cw': record.code_cw,
                'city': record.city,
                'customer_order': record.customer_order,
                'hbl': record.hbl,
                'motor_ship': record.motor_ship,
                'position': record.position,
                'destination': record.destination,
                'text_weight': record.text_weight,
                'volume': record.volume,
                'salesman_cw_id': record.salesman_cw_id.id or False,
            }))

        inv_data = {
            'company_id': self[0].company_id.id,
            'partner_id': self[0].partner_id.id,
            'move_type': self[0].move_type,
            'journal_id': self[0].journal_id.id,
            'currency_id': target_currency.id,
            'invoice_date': date,
            'invoice_payment_term_id': self[0].invoice_payment_term_id.id or False,
            'current_exchange_rate': self[0].current_exchange_rate,
            'invoice_line_ids': lines,
            'ref_inv_cw_ids': ref_data,
            'invoice_merge': True,
            'salesman_cw_txt': self._join_field_values('salesman_cw_id'),
            'code_cw': self._join_field_values('code_cw'),
            'position': self._join_field_values('position'),
            'hbl': self._join_field_values('hbl'),
            'volume': self._join_field_values('volume'),
            'motor_ship': self._join_field_values('motor_ship'),
            'shipmentid': self._join_field_values('shipmentid'),
            'department_code': self._join_field_values('department_code'),
            'eta_txt': self._join_field_datetime('eta'),
            'etd_txt': self._join_field_datetime('etd'),
            'service_level': self._join_field_values('service_level'),
            'origin': self._join_field_values('origin'),
            'destination': self._join_field_values('destination'),
            'customer_order': self._join_field_values('customer_order'),
            'text_weight': self._join_field_values('text_weight'),
        }
        invoice = self.env['account.move'].create(inv_data)

        self.button_cancel()

        return invoice

    def _prepare_merge_invoice_line_vals_ecargo(self, line, target_currency, company, date):
        """Build the (0, 0, vals) tuple for one merged invoice line,
        converting its price to ``target_currency`` when needed and keeping
        the original amount/currency/source for traceability.

        The purchase order line is carried over too: it is what links an
        invoice to its purchase order (purchase.order.invoice_ids and the
        billed quantities are computed from it), so without it the merged
        invoice would not be attached to the order once the source invoices
        are cancelled.
        """
        origin_currency = line.currency_id
        if origin_currency != target_currency:
            rate = self._get_standard_conversion_rate_ecargo(
                origin_currency, target_currency, company, date)
            price_unit = target_currency.round(line.price_unit * rate)
        else:
            rate = 1.0
            price_unit = line.price_unit

        return {
            'product_id': line.product_id.id,
            'name': line.name,
            'quantity': line.quantity,
            'price_unit': price_unit,
            'discount': line.discount,
            'tax_ids': [(6, 0, line.tax_ids.ids)],
            'analytic_distribution': line.analytic_distribution,
            'product_uom_id': line.product_uom_id.id or False,
            'purchase_line_id': line.purchase_line_id.id or False,
            'origin_move_id': line.move_id.id,
            'origin_currency_id': origin_currency.id,
            'origin_price_unit': line.price_unit,
            'origin_exchange_rate': rate,
        }

    def _check_conversion_rate_exists_ecargo(self, currency, company, date):
        """Raise a ValidationError if there is no exchange rate configured
        to convert ``currency`` at ``date``.

        Standard Odoo (res.currency._get_rates) silently falls back to a
        rate of 1.0 when no res.currency.rate record exists, instead of
        raising an error, so this check has to be done explicitly.
        """
        company_currency = company.currency_id
        if currency == company_currency:
            return

        root_company = company.root_id
        rate_exists = bool(self.env['res.currency.rate'].search_count([
            ('currency_id', '=', currency.id),
            ('company_id', 'in', (False, root_company.id)),
            ('name', '<=', date),
        ], limit=1))
        if not rate_exists:
            raise ValidationError(_(
                'There is no exchange rate configured to convert %(currency)s '
                'for the selected date %(date)s.'
            ) % {'currency': currency.name, 'date': date})

    def _get_standard_conversion_rate_ecargo(self, from_currency, to_currency, company, date):
        """Return Odoo's standard exchange rate (TRM) between two
        currencies, after checking both legs actually have a configured
        rate. No conditioned/negotiated rate adjustment is applied here.
        """
        self._check_conversion_rate_exists_ecargo(from_currency, company, date)
        self._check_conversion_rate_exists_ecargo(to_currency, company, date)
        return self.env['res.currency']._get_conversion_rate(
            from_currency, to_currency, company, date)

    def write(self, vals):
        """Force-recompute merged invoice lines from their origin amount on
        every save that touches the currency or the date, regardless of
        what any onchange did in the browser beforehand.

        Other installed modules (e.g. a conditioned/negotiated exchange
        rate feature) may define their own @api.onchange('currency_id') on
        account.move: Odoo runs every onchange registered for a changed
        field, from every module, with no guaranteed order between modules
        that are not in a dependency relationship. So the *live* preview in
        the form while editing can be affected by another module's onchange
        running after ours. This override is the actual guarantee: it makes
        sure the amount that ends up persisted is always Odoo's standard TRM
        applied to the original amount, never a conditioned/cumulative one,
        independently of onchange ordering.
        """
        res = super().write(vals)
        if 'currency_id' in vals or 'invoice_date' in vals:
            for move in self.filtered('invoice_merge'):
                move._recompute_merge_currency_lines_ecargo()
        return res

    def _get_merge_currency_convertible_lines_ecargo(self):
        return self.invoice_line_ids.filtered(
            lambda l: l.display_type == 'product' and l.origin_currency_id)

    def _recompute_merge_currency_lines_ecargo(self):
        """Recompute every merged product line's price_unit from its stored
        origin amount/currency, using Odoo's standard exchange rate (TRM)
        for the invoice's current currency and date. Shared by the onchange
        below (live preview) and by write() (the actual persisted result).
        """
        self.ensure_one()
        if not self.invoice_merge or self.state != 'draft' or not self.currency_id:
            return

        product_lines = self._get_merge_currency_convertible_lines_ecargo()
        if not product_lines:
            return

        target_currency = self.currency_id
        company = self.company_id or self.env.company
        date = self.invoice_date or fields.Date.context_today(self)

        for line in product_lines:
            if line.origin_currency_id == target_currency:
                line.price_unit = line.origin_price_unit
                line.origin_exchange_rate = 1.0
                continue
            rate = self._get_standard_conversion_rate_ecargo(
                line.origin_currency_id, target_currency, company, date)
            line.price_unit = target_currency.round(line.origin_price_unit * rate)
            line.origin_exchange_rate = rate

    @api.onchange('currency_id', 'invoice_date')
    def _onchange_currency_or_date_convert_lines_ecargo(self):
        if not self.invoice_merge or self.state != 'draft' or not self.currency_id:
            return
        if not self._get_merge_currency_convertible_lines_ecargo():
            return

        target_currency = self.currency_id
        date = self.invoice_date or fields.Date.context_today(self)
        self._recompute_merge_currency_lines_ecargo()

        return {
            'warning': {
                'title': _("Currency conversion applied"),
                'message': _(
                    "The merged invoice lines were converted to %(currency)s "
                    "using the standard exchange rate (TRM) for %(date)s."
                ) % {'currency': target_currency.name, 'date': date},
            },
        }
