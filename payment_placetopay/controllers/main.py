# -*- coding: utf-8 -*-

import pprint

from odoo import http
from odoo.http import request

from odoo.addons.payment.logging import get_payment_logger
from odoo.addons.payment_placetopay import const


_logger = get_payment_logger(__name__)


class PlacetoPayController(http.Controller):

    @http.route(const.PAYMENT_RETURN_ROUTE, type='http', methods=['GET'], auth='public')
    def placetopay_return_from_checkout(self, **data):
        """Process the session of the transaction after the redirection from PlacetoPay.

        :param dict data: The redirection data; `ref` holds the transaction reference.
        """
        _logger.info("Handling redirection from PlacetoPay with data:\n%s", pprint.pformat(data))
        tx_sudo = request.env['payment.transaction'].sudo()._placetopay_search_from_notification(
            data
        )
        tx_sudo._placetopay_fetch_and_process()
        return request.redirect('/payment/status')

    @http.route(
        [const.WEBHOOK_ROUTE, f'{const.WEBHOOK_ROUTE}/<path:reference>'],
        type='http', auth='public', methods=['POST'], csrf=False,
    )
    def placetopay_webhook(self, reference=None, **_kwargs):
        """Process the notification sent by PlacetoPay to the webhook.

        The notification only tells which session changed: its status is re-read from the API
        before updating the transaction.

        :param str reference: The transaction reference embedded in the webhook URL.
        :param dict _kwargs: The extra query parameters.
        :return: An empty string to acknowledge the notification.
        :rtype: str
        """
        data = request.get_json_data()
        _logger.info("Notification received from PlacetoPay with data:\n%s", pprint.pformat(data))
        tx_sudo = request.env['payment.transaction'].sudo()._placetopay_search_from_notification(
            {'requestId': data.get('requestId'), 'ref': reference}
        )
        if tx_sudo:
            tx_sudo._placetopay_fetch_and_process()
        else:
            _logger.warning("No PlacetoPay transaction found for notification %s.", data)
        return ''  # Acknowledge the notification to avoid getting spammed.
