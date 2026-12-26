# -*- coding: utf-8 -*-
import json
import logging

from odoo import http
from odoo.exceptions import UserError
from odoo.http import request

_logger = logging.getLogger(__name__)


class SafraKissController(http.Controller):
    """Endpoint compatible con SIRIUS para el Orchestrator de KISS: solo cambia la URL (url.sirius)."""

    def _json(self, datos, status=200):
        return request.make_json_response(datos, status=status)

    @http.route('/kiss/order/OrderList', type='http', auth='bearer', methods=['POST'], csrf=False, save_session=False)
    def order_list(self, **kw):
        try:
            body = json.loads(request.httprequest.get_data() or b'{}')
            docnums = body.get('DocNum') or []
            return self._json(request.env['safra.kiss.api'].order_list(docnums))
        except UserError as e:
            return self._json({'error': str(e)}, status=422)
        except (ValueError, TypeError) as e:
            return self._json({'error': 'JSON inválido: %s' % e}, status=400)

    @http.route('/kiss/health', type='http', auth='bearer', methods=['GET'], csrf=False, save_session=False)
    def health(self, **kw):
        return self._json({'ok': True, 'db': request.db, 'user': request.env.user.login})
