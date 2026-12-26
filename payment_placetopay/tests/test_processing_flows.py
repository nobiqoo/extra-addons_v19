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
class TestProcessingFlows(PlacetoPayCommon, PaymentHttpCommon):

    @mute_logger('odoo.addons.payment_placetopay.controllers.main')
    def test_return_from_checkout_processes_the_session(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        url = self._build_url(const.PAYMENT_RETURN_ROUTE)
        with patch(SEND_API_REQUEST, return_value=self._session_data('APPROVED')):
            response = self._make_http_get_request(url, params={'ref': tx.reference})
        self.assertEqual(response.status_code, 200)  # Followed the redirect to /payment/status.
        self.assertEqual(tx.state, 'done')

    @mute_logger('odoo.addons.payment_placetopay.controllers.main')
    def test_webhook_with_reference_in_url(self):
        """The notificationUrl carries the reference; that route must exist."""
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        url = self._build_url(f'{const.WEBHOOK_ROUTE}/{tx.reference}')
        with patch(SEND_API_REQUEST, return_value=self._session_data('APPROVED')):
            response = self._make_json_request(url, data=self._session_data('APPROVED'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(tx.state, 'done')

    @mute_logger('odoo.addons.payment_placetopay.controllers.main')
    def test_webhook_without_reference_uses_request_id(self):
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        url = self._build_url(const.WEBHOOK_ROUTE)
        with patch(SEND_API_REQUEST, return_value=self._session_data('REJECTED')):
            response = self._make_json_request(url, data=self._session_data('REJECTED'))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(tx.state, 'cancel')

    @mute_logger('odoo.addons.payment_placetopay.controllers.main')
    def test_webhook_status_is_not_trusted(self):
        """A notification saying APPROVED must not confirm a session the API reports PENDING."""
        tx = self._create_transaction(flow='redirect', provider_reference=self.request_id)
        url = self._build_url(const.WEBHOOK_ROUTE)
        with patch(SEND_API_REQUEST, return_value=self._session_data('PENDING')):
            self._make_json_request(url, data=self._session_data('APPROVED'))
        self.assertEqual(tx.state, 'pending')

    @mute_logger('odoo.addons.payment_placetopay.controllers.main')
    def test_webhook_unknown_session_is_acknowledged(self):
        url = self._build_url(const.WEBHOOK_ROUTE)
        with patch(SEND_API_REQUEST) as mock:
            response = self._make_json_request(url, data={'requestId': 999, 'status': {}})
        self.assertEqual(response.status_code, 200)
        mock.assert_not_called()
