# -*- coding: utf-8 -*-

from odoo.addons.payment.tests.common import PaymentCommon


class PlacetoPayCommon(PaymentCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        cls.provider = cls._prepare_provider('placetopay', update_values={
            'placetopay_login': 'prod-login',
            'placetopay_secretkey': 'prod-secret',
            'placetopay_test_login': 'test-login',
            'placetopay_test_secretkey': 'test-secret',
            'placetopay_test_login_card': 'test-card-login',
            'placetopay_test_secretkey_card': 'test-card-secret',
            'placetopay_login_card': 'prod-card-login',
            'placetopay_secretkey_card': 'prod-card-secret',
            'placetopay_fund_account': '1234567890',
        })
        cls.currency = cls._enable_currency('COP')
        cls.amount = 150000.0
        cls.pm_pse = cls.env.ref('payment.payment_method_pse')
        cls.pm_card = cls.env.ref('payment.payment_method_card')
        cls.payment_method_id = cls.pm_pse.id
        cls.request_id = '123456'
        cls.process_url = f'https://checkout-test.placetopay.com/spa/session/{cls.request_id}/abc'

    def _session_data(self, status, amount=None, currency='COP', payment_method='pse'):
        """Return a PlacetoPay `query session` response with the given status."""
        return {
            'requestId': int(self.request_id),
            'status': {
                'status': status,
                'reason': '00',
                'message': f'La petición se encuentra en estado {status}',
                'date': '2026-12-21T10:00:00-05:00',
            },
            'request': {
                'payment': {
                    'reference': self.provider.placetopay_fund_account,
                    'amount': {
                        'currency': currency,
                        'total': self.amount if amount is None else amount,
                    },
                },
                'fields': [{'keyword': '_processUrl_', 'value': self.process_url}],
            },
            'payment': [{'paymentMethod': payment_method, 'status': {'status': status}}],
        }
