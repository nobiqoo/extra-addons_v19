# -*- coding: utf-8 -*-

import hashlib
import secrets
from base64 import b64encode
from datetime import datetime

import pytz

from odoo import _, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.urls import urljoin

from odoo.addons.payment.logging import get_payment_logger
from odoo.addons.payment_placetopay import const


_logger = get_payment_logger(__name__)


class PaymentProvider(models.Model):
    _inherit = 'payment.provider'

    code = fields.Selection(
        selection_add=[('placetopay', "PlacetoPay")], ondelete={'placetopay': 'set default'}
    )
    placetopay_login = fields.Char(
        string="PlacetoPay Login", required_if_provider='placetopay', groups='base.group_system'
    )
    placetopay_secretkey = fields.Char(
        string="PlacetoPay secretKey", required_if_provider='placetopay', groups='base.group_system'
    )
    placetopay_test_login = fields.Char(
        string="PlacetoPay Login Test", required_if_provider='placetopay',
        groups='base.group_system',
    )
    placetopay_test_secretkey = fields.Char(
        string="PlacetoPay secretKey Test", required_if_provider='placetopay',
        groups='base.group_system',
    )
    placetopay_fund_account = fields.Char(
        string="PlacetoPay Fund Account", required_if_provider='placetopay',
        groups='base.group_system',
    )
    placetopay_login_card = fields.Char(
        string="PlacetoPay Card Login", required_if_provider='placetopay',
        groups='base.group_system',
    )
    placetopay_secretkey_card = fields.Char(
        string="PlacetoPay Card secretKey", required_if_provider='placetopay',
        groups='base.group_system',
    )
    placetopay_test_login_card = fields.Char(
        string="PlacetoPay Card Login Test", required_if_provider='placetopay',
        groups='base.group_system',
    )
    placetopay_test_secretkey_card = fields.Char(
        string="PlacetoPay Card secretKey Test", required_if_provider='placetopay',
        groups='base.group_system',
    )

    # === BUSINESS METHODS === #

    def _get_supported_currencies(self):
        """Override of `payment` to return the supported currencies."""
        supported_currencies = super()._get_supported_currencies()
        if self.code == 'placetopay':
            supported_currencies = supported_currencies.filtered(
                lambda c: c.name in const.SUPPORTED_CURRENCIES
            )
        return supported_currencies

    def _get_default_payment_method_codes(self):
        """Override of `payment` to return the default payment method codes."""
        self.ensure_one()
        if self.code != 'placetopay':
            return super()._get_default_payment_method_codes()
        return set(const.DEFAULT_PAYMENT_METHODS_CODES)

    def _placetopay_get_credentials(self, card=False):
        """Return the login and secret key to use, depending on the state and the flow.

        The card flow uses its own credentials when they are set, and falls back to the PSE ones
        otherwise.

        :param bool card: Whether the credentials are for the card flow.
        :return: The login and the secret key.
        :rtype: tuple
        """
        self.ensure_one()
        if self.state == 'test':
            login, secret_key = self.placetopay_test_login, self.placetopay_test_secretkey
            if card:
                login = self.placetopay_test_login_card or login
                secret_key = self.placetopay_test_secretkey_card or secret_key
        else:
            login, secret_key = self.placetopay_login, self.placetopay_secretkey
            if card:
                login = self.placetopay_login_card or login
                secret_key = self.placetopay_secretkey_card or secret_key
        return login, secret_key

    def _placetopay_authenticate_payload(self, card=False):
        """Build the `auth` block that PlacetoPay expects in the body of every request.

        See https://docs.placetopay.dev/checkout/authentication

        :param bool card: Whether the request belongs to the card flow.
        :return: The `auth` block and the moment it was generated (Bogotá time).
        :rtype: tuple
        :raise ValidationError: If the provider is not properly configured.
        """
        self.ensure_one()
        login, secret_key = self._placetopay_get_credentials(card=card)
        if not (login and secret_key and self.placetopay_fund_account):
            raise ValidationError(_("PlacetoPay: The payment provider is not properly configured."))

        now = datetime.now(pytz.utc).astimezone(pytz.timezone('America/Bogota'))
        seed = now.isoformat(timespec='seconds')
        raw_nonce = secrets.token_bytes(16)
        tran_key = b64encode(
            hashlib.sha256(raw_nonce + seed.encode() + secret_key.encode()).digest()
        ).decode()
        return {
            'login': login,
            'tranKey': tran_key,
            'seed': seed,
            'nonce': b64encode(raw_nonce).decode(),
        }, now

    # === REQUEST HELPERS === #

    def _build_request_url(self, endpoint, **kwargs):
        """Override of `payment` to build the request URL."""
        if self.code != 'placetopay':
            return super()._build_request_url(endpoint, **kwargs)
        base_url = const.API_URL_TEST if self.state == 'test' else const.API_URL_PROD
        return urljoin(base_url, endpoint)

    def _build_request_headers(self, method, endpoint, payload, **kwargs):
        """Override of `payment` to build the request headers."""
        if self.code != 'placetopay':
            return super()._build_request_headers(method, endpoint, payload, **kwargs)
        return {'Content-Type': 'application/json'}

    def _parse_response_error(self, response):
        """Override of `payment` to parse the error message."""
        if self.code != 'placetopay':
            return super()._parse_response_error(response)
        status = response.json().get('status', {})
        return _("%(message)s (code %(reason)s)",
                 message=status.get('message', ''), reason=status.get('reason', ''))
