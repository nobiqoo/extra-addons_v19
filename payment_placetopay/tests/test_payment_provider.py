# -*- coding: utf-8 -*-

import hashlib
from base64 import b64decode, b64encode

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.payment_placetopay import const
from odoo.addons.payment_placetopay.tests.common import PlacetoPayCommon


@tagged('post_install', '-at_install')
class TestPaymentProvider(PlacetoPayCommon):

    def test_incompatible_with_unsupported_currencies(self):
        """PlacetoPay is filtered out for currencies it does not support."""
        compatible_providers = self.env['payment.provider']._get_compatible_providers(
            self.company_id, self.partner.id, self.amount, currency_id=self.env.ref('base.AFN').id
        )
        self.assertNotIn(self.provider, compatible_providers)

    def test_compatible_with_cop(self):
        compatible_providers = self.env['payment.provider']._get_compatible_providers(
            self.company_id, self.partner.id, self.amount, currency_id=self.currency.id
        )
        self.assertIn(self.provider, compatible_providers)

    def test_request_url_depends_on_state(self):
        self.assertEqual(
            self.provider._build_request_url('/api/session'), f'{const.API_URL_TEST}/api/session'
        )
        self.provider.state = 'enabled'
        self.assertEqual(
            self.provider._build_request_url('/api/session'), f'{const.API_URL_PROD}/api/session'
        )

    def test_auth_payload_tran_key(self):
        """The tranKey is base64(sha256(nonce + seed + secretKey)) with the raw nonce."""
        auth, _now = self.provider._placetopay_authenticate_payload()
        self.assertEqual(auth['login'], 'test-login')
        expected = b64encode(hashlib.sha256(
            b64decode(auth['nonce']) + auth['seed'].encode() + b'test-secret'
        ).digest()).decode()
        self.assertEqual(auth['tranKey'], expected)

    def test_card_credentials_with_fallback(self):
        auth, _now = self.provider._placetopay_authenticate_payload(card=True)
        self.assertEqual(auth['login'], 'test-card-login')
        # The card credentials are required on save: check the fallback on a draft record.
        provider = self.env['payment.provider'].new({
            'code': 'placetopay',
            'state': 'test',
            'placetopay_test_login': 'test-login',
            'placetopay_test_secretkey': 'test-secret',
            'placetopay_fund_account': '1234567890',
        })
        auth, _now = provider._placetopay_authenticate_payload(card=True)
        self.assertEqual(auth['login'], 'test-login')

    def test_missing_fund_account_raises(self):
        self.provider.state = 'disabled'
        self.provider.placetopay_fund_account = False
        with self.assertRaises(ValidationError):
            self.provider._placetopay_authenticate_payload()
