# -*- coding: utf-8 -*-

from datetime import timedelta
from urllib.parse import quote as url_quote

from werkzeug.urls import url_decode, url_parse

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.http import request
from odoo.tools import float_round
from odoo.tools.urls import urljoin

from odoo.addons.payment.logging import get_payment_logger
from odoo.addons.payment_placetopay import const


_logger = get_payment_logger(__name__)


class PaymentTransaction(models.Model):
    _inherit = 'payment.transaction'

    placetopay_flow = fields.Selection(
        string="PlacetoPay Flow", selection=[('pse', "PSE"), ('card', "Card")], readonly=True
    )

    # === RENDERING === #

    def _get_specific_rendering_values(self, processing_values):
        """Override of `payment` to create the PlacetoPay session and return its redirect values.

        Note: self.ensure_one() from `_get_rendering_values`.

        :param dict processing_values: The generic and specific processing values of the transaction
        :return: The dict of provider-specific rendering values.
        :rtype: dict
        """
        if self.provider_code != 'placetopay':
            return super()._get_specific_rendering_values(processing_values)

        try:
            payload = self._placetopay_prepare_session_request_payload()
            response_content = self._send_api_request('POST', '/api/session', json=payload)
        except ValidationError as error:
            self._set_error(str(error))
            return {}

        # The request id identifies the session in every later query and notification.
        self.provider_reference = response_content.get('requestId')

        # Extract the payment link URL and params and embed them in the redirect form.
        api_url = response_content.get('processUrl')
        url_params = url_decode(url_parse(api_url).query)
        return {
            'api_url': api_url,
            'url_params': url_params,  # Encode the params as inputs to preserve them.
        }

    def _placetopay_is_card_flow(self):
        """Return whether the transaction goes through the card flow (vs. PSE)."""
        self.ensure_one()
        return self.primary_payment_method_id.code == 'card'

    def _placetopay_get_amount(self):
        """Return the transaction amount rounded the way PlacetoPay expects it."""
        self.ensure_one()
        decimal_places = const.CURRENCY_DECIMALS.get(self.currency_id.name)
        if decimal_places is None:
            return self.amount
        return float_round(self.amount, decimal_places, rounding_method='DOWN')

    def _placetopay_prepare_session_request_payload(self):
        """Create the payload of the session request based on the transaction values.

        See https://docs.placetopay.dev/checkout/api/reference/session#create-a-session

        :return: The request payload.
        :rtype: dict
        """
        self.ensure_one()
        base_url = self.provider_id.get_base_url()
        return_url = f'{urljoin(base_url, const.PAYMENT_RETURN_ROUTE)}?ref={url_quote(self.reference)}'
        # Append the reference to identify the transaction from the webhook notification data.
        webhook_url = urljoin(base_url, f'{const.WEBHOOK_ROUTE}/{url_quote(self.reference)}')

        is_card = self._placetopay_is_card_flow()
        self.placetopay_flow = 'card' if is_card else 'pse'
        auth, now = self.provider_id._placetopay_authenticate_payload(card=is_card)
        payment_method = '' if is_card else const.PAYMENT_METHODS_MAPPING.get(
            self.payment_method_id.code, ''
        )
        return {
            'locale': 'es_CO',
            'auth': auth,
            'payment': {
                # PlacetoPay reconciles the payments against the fund account, not the Odoo ref.
                'reference': self.provider_id.placetopay_fund_account,
                'description': f'Pago de {self.amount} {self.currency_id.name}'[:50],
                'amount': {
                    'currency': self.currency_id.name,
                    'total': self._placetopay_get_amount(),
                },
            },
            'expiration': (now + timedelta(minutes=15)).isoformat(),
            'returnUrl': return_url,
            'cancelUrl': return_url,
            'notificationUrl': webhook_url,
            'ipAddress': request.httprequest.remote_addr if request else '127.0.0.1',
            'userAgent': request.httprequest.user_agent.string if request else 'Odoo',
            'paymentMethod': payment_method,
            'buyer': self._placetopay_get_buyer_values(),
        }

    def _placetopay_get_buyer_values(self):
        """Return the buyer values for the PlacetoPay payload.

        The document type and the split names come from the Colombian localization
        (`l10n_latam_base` and `l10n_co_data_bloodo`); they are read only when installed, so the
        module does not depend on them.

        :return: The buyer values.
        :rtype: dict
        """
        self.ensure_one()
        partner = self.partner_id
        if not partner:
            return {}
        id_type = partner._fields.get('l10n_latam_identification_type_id') \
            and partner.l10n_latam_identification_type_id
        dian_code = id_type and 'dian_code' in id_type._fields and id_type.dian_code
        has_split_names = 'name1' in partner._fields and 'lastname1' in partner._fields
        is_person = not partner.is_company
        return {
            'document': partner.vat or '',
            'documentType': const.IDENTIFICATION_TYPE_MAPPING.get(dian_code, ''),
            'name': (is_person and has_split_names and partner.name1) or self.partner_name or '',
            'surname': (is_person and has_split_names and partner.lastname1) or '',
            'company': partner.name if partner.is_company else '',
            'email': self.partner_email or '',
            'mobile': self.partner_phone or '',
        }

    # === PROCESSING === #

    @api.model
    def _extract_reference(self, provider_code, payment_data):
        """Override of `payment` to extract the reference from the payment data."""
        if provider_code != 'placetopay':
            return super()._extract_reference(provider_code, payment_data)
        return payment_data.get('ref')

    @api.model
    def _placetopay_search_from_notification(self, data):
        """Find the transaction a PlacetoPay redirection or notification refers to.

        PlacetoPay receives the fund account as payment reference, so the Odoo reference travels
        in the return/webhook URLs (`ref`) and the session in `requestId`.

        :param dict data: The `ref` and/or the `requestId` received.
        :return: The transaction, if found.
        :rtype: payment.transaction
        """
        tx = self.browse()
        if request_id := data.get('requestId'):
            tx = self.search([
                ('provider_reference', '=', str(request_id)), ('provider_code', '=', 'placetopay'),
            ], limit=1)
        if not tx and data.get('ref'):
            tx = self._search_by_reference('placetopay', data)
        return tx

    def _placetopay_fetch_and_process(self):
        """Query the PlacetoPay session and update the transactions with its verified data.

        The status that comes in the redirection or in the webhook is never trusted: it is always
        re-read from the API with the provider credentials.

        :return: None
        """
        for tx in self.filtered(lambda t: t.provider_code == 'placetopay'):
            if not tx.provider_reference:
                _logger.warning("Transaction %s has no PlacetoPay session to query.", tx.reference)
                continue
            try:
                auth, _now = tx.provider_id._placetopay_authenticate_payload(
                    card=tx.placetopay_flow == 'card'
                )
                verified_data = tx._send_api_request(
                    'POST', f'/api/session/{tx.provider_reference}', json={'auth': auth}
                )
            except ValidationError:
                _logger.exception("Unable to verify the PlacetoPay data of %s.", tx.reference)
                continue
            tx._process('placetopay', verified_data)

    def _extract_amount_data(self, payment_data):
        """Override of `payment` to extract the amount and currency from the session data."""
        if self.provider_code != 'placetopay':
            return super()._extract_amount_data(payment_data)

        amount_data = payment_data.get('request', {}).get('payment', {}).get('amount', {})
        if not amount_data.get('total'):
            return None  # The session was queried with our own credentials; nothing to check.
        currency_code = amount_data.get('currency')
        return {
            'amount': float(amount_data['total']),
            'currency_code': currency_code,
            'precision_digits': const.CURRENCY_DECIMALS.get(currency_code),
        }

    def _apply_updates(self, payment_data):
        """Override of `payment` to update the transaction based on the session data."""
        if self.provider_code != 'placetopay':
            return super()._apply_updates(payment_data)

        process_url = next((
            field.get('value', '')
            for field in payment_data.get('request', {}).get('fields', [])
            if field.get('keyword') == '_processUrl_'
        ), '')

        # Update the payment method.
        payments = payment_data.get('payment') or [{}]
        payment_method_type = payments[0].get('paymentMethod', '')
        for odoo_code, placetopay_codes in const.PAYMENT_METHODS_MAPPING.items():
            if payment_method_type in placetopay_codes.split(','):
                payment_method_type = odoo_code
                break
        payment_method = self.env['payment.method']._get_from_code(
            payment_method_type, mapping=const.PAYMENT_METHODS_MAPPING
        )
        # Fall back to "unknown" if the payment method is not found (and if "unknown" is found), as
        # the user might have picked a different payment method than on Odoo's payment form.
        if not payment_method and payment_method_type:
            payment_method = self.env['payment.method'].search([('code', '=', 'unknown')], limit=1)
        self.payment_method_id = payment_method or self.payment_method_id

        # Update the payment state.
        status = payment_data.get('status', {})
        payment_status = status.get('status', '')
        if not payment_status:
            self._set_error(_("Received data with missing status."))
            return

        status_detail = status.get('message', '')
        status_date = status.get('date', '')
        state_message = '%s%s%s' % (
            status_detail and f'({status_detail})' or '',
            status_date and f'\n({status_date})' or '',
            process_url and f'\n({process_url})' or '',
        )
        if payment_status in const.TRANSACTION_STATUS_MAPPING['pending']:
            self._set_pending(state_message=state_message)
        elif payment_status in const.TRANSACTION_STATUS_MAPPING['done']:
            self._set_done(state_message=state_message)
        elif payment_status in const.TRANSACTION_STATUS_MAPPING['canceled']:
            self._set_canceled(state_message=state_message)
        elif payment_status in const.TRANSACTION_STATUS_MAPPING['error']:
            _logger.warning(
                "Received data for transaction %s with status %s and error message: %s.",
                self.reference, payment_status, status_detail,
            )
            self._set_error(_("PlacetoPay: %s", status_detail or payment_status))
        else:  # Classify unsupported payment status as the `error` tx state.
            _logger.warning(
                "Received data for transaction %s with invalid payment status: %s.",
                self.reference, payment_status,
            )
            self._set_error(_("Received data with invalid status: %s.", payment_status))

    @api.model
    def _cron_placetopay_check_pending(self):
        """Re-query the PlacetoPay sessions of the pending transactions."""
        self.search([
            ('provider_code', '=', 'placetopay'), ('state', '=', 'pending'),
        ])._placetopay_fetch_and_process()
