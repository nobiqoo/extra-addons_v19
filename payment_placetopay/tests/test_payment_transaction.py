# -*- coding: utf-8 -*-

from unittest.mock import patch

from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.payment.tests.http_common import PaymentHttpCommon
from odoo.addons.payment_placetopay import const
from odoo.addons.payment_placetopay.tests.common import PlacetoPayCommon


SEND_API_REQUEST = (
    'odoo.addons.payment.models.payment_transaction.PaymentTransaction._send_api_request'
)


@tagged('post_install', '-at_install')
class TestPaymentTransaction(PlacetoPayCommon, PaymentHttpCommon):

    def test_session_payload_pse(self):
        tx = self._create_transaction(flow='redirect')
        payload = tx._placetopay_prepare_session_request_payload()
        return_url = self._build_url(const.PAYMENT_RETURN_ROUTE)
        self.assertEqual(tx.placetopay_flow, 'pse')
        self.assertEqual(payload['auth']['login'], 'test-login')
        self.assertEqual(payload['payment']['reference'], '1234567890')
        self.assertEqual(payload['payment']['amount'], {'currency': 'COP', 'total': self.amount})
        self.assertLessEqual(len(payload['payment']['description']), 50)
        self.assertEqual(payload['paymentMethod'], 'pse')
        self.assertEqual(payload['returnUrl'], f'{return_url}?ref=Test%20Transaction')
        self.assertEqual(payload['cancelUrl'], payload['returnUrl'])
        self.assertEqual(
            payload['notificationUrl'],
            self._build_url(f'{const.WEBHOOK_ROUTE}/Test%20Transaction'),
        )
        self.assertEqual(payload['buyer']['email'], tx.partner_email)

    def test_session_payload_card(self):
        tx = self._create_transaction(flow='redirect', payment_method_id=self.pm_card.id)
        payload = tx._placetopay_prepare_session_request_payload()
        self.assertEqual(tx.placetopay_flow, 'card')
        self.assertEqual(payload['auth']['login'], 'test-card-login')
        self.assertEqual(payload['paymentMethod'], '')

    def test_session_payload_card_brand_uses_card_flow(self):
        """A brand (e.g. Visa) is a card: it must use the card credentials."""
        visa = self.env.ref('payment.payment_method_visa')
        tx = self._create_transaction(flow='redirect', payment_method_id=visa.id)
        tx._placetopay_prepare_session_request_payload()
        self.assertEqual(tx.placetopay_flow, 'card')

    @mute_logger('odoo.addons.payment.models.payment_transaction')
    def test_redirect_form_and_provider_reference(self):
        tx = self._create_transaction(flow='redirect')
        with patch(SEND_API_REQUEST, return_value={
            'requestId': int(self.request_id), 'processUrl': self.process_url,
        }) as mock:
            processing_values = tx._get_processing_values()
        self.assertEqual(mock.call_args.args[:2], ('POST', '/api/session'))
        self.assertEqual(tx.provider_reference, self.request_id)
        form_info = self._extract_values_from_html_form(processing_values['redirect_form_html'])
        self.assertEqual(form_info['action'], self.process_url)
        self.assertEqual(form_info['method'], 'get')

    def _process_with(self, tx, session_data):
        with patch(SEND_API_REQUEST, return_value=session_data) as mock:
            tx._placetopay_fetch_and_process()
        return mock

    def test_approved_sets_done(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        mock = self._process_with(tx, self._session_data('APPROVED'))
        self.assertEqual(mock.call_args.args[:2], ('POST', f'/api/session/{self.request_id}'))
        self.assertIn('auth', mock.call_args.kwargs['json'])
        self.assertEqual(tx.state, 'done')
        self.assertIn(self.process_url, tx.state_message)

    def test_pending_sets_pending(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        self._process_with(tx, self._session_data('PENDING'))
        self.assertEqual(tx.state, 'pending')

    def test_rejected_sets_canceled(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        self._process_with(tx, self._session_data('REJECTED'))
        self.assertEqual(tx.state, 'cancel')

    @mute_logger('odoo.addons.payment_placetopay.models.payment_transaction')
    def test_partial_expired_sets_error(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        self._process_with(tx, self._session_data('PARTIAL_EXPIRED'))
        self.assertEqual(tx.state, 'error')

    @mute_logger('odoo.addons.payment.models.payment_transaction')
    def test_amount_mismatch_sets_error(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        self._process_with(tx, self._session_data('APPROVED', amount=1000.0))
        self.assertEqual(tx.state, 'error')

    def test_pending_then_approved(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        self._process_with(tx, self._session_data('PENDING'))
        self._process_with(tx, self._session_data('APPROVED'))
        self.assertEqual(tx.state, 'done')

    def test_card_brand_from_session_maps_to_card(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        self._process_with(tx, self._session_data('APPROVED', payment_method='visa'))
        self.assertEqual(tx.payment_method_id, self.pm_card)

    def test_card_flow_queries_with_card_credentials(self):
        tx = self._create_transaction(
            flow='redirect', provider_reference=self.request_id, placetopay_flow='card',
        )
        mock = self._process_with(tx, self._session_data('APPROVED'))
        self.assertEqual(mock.call_args.kwargs['json']['auth']['login'], 'test-card-login')

    def test_cron_processes_pending_transactions(self):
        tx = self._create_transaction(
            flow='redirect', provider_reference=self.request_id, state='pending',
        )
        with patch(SEND_API_REQUEST, return_value=self._session_data('APPROVED')):
            self.env['payment.transaction']._cron_placetopay_check_pending()
        self.assertEqual(tx.state, 'done')
