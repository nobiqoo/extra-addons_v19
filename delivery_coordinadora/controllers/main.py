# -*- coding: utf-8 -*-
import base64
import binascii
import hmac
import json
import logging

from odoo import http
from odoo.http import request

_logger = logging.getLogger(__name__)


class CoordinadoraPush(http.Controller):
    """Webhook de Push Tracking de Coordinadora (Pub/Sub con el JSON en Base64).

    Coordinadora no admite autenticación: el secreto viaja en la URL registrada (?token=...) o en el header X-Push-Token.
    Sin secreto configurado responde 401 a todo (cerrado por defecto).
    """

    @http.route('/coordinadora/push/tracking', type='http', auth='public', methods=['POST'], csrf=False, save_session=False)
    def push_tracking(self, **kw):
        token = request.httprequest.args.get('token') or request.httprequest.headers.get('X-Push-Token') or ''
        carriers = request.env['delivery.carrier'].sudo().search([('delivery_type', '=', 'coordinadora'),
                                                                  ('coordinadora_push_token', '!=', False)])
        if not token or not any(hmac.compare_digest(token, c.coordinadora_push_token) for c in carriers):
            return request.make_json_response({'error': 'unauthorized'}, status=401)
        try:
            sobre = json.loads(request.httprequest.get_data() or b'{}')
            data = (sobre.get('message') or {}).get('data')
            if not data:
                return request.make_json_response({'error': 'message.data requerido'}, status=400)
            datos = json.loads(base64.b64decode(data).decode('utf-8'))
        except (ValueError, binascii.Error, UnicodeDecodeError) as e:
            return request.make_json_response({'error': 'mensaje inválido: %s' % e}, status=400)
        guia = str(datos.get('tracking_number') or '').strip()
        picking = request.env['stock.picking'].sudo().search([('carrier_tracking_ref', '=', guia)], limit=1) if guia else False
        if picking:
            picking._coordinadora_registrar_evento(datos)
        else:
            _logger.info('Push Coordinadora para guía desconocida %s', guia)
        return request.make_json_response({'ok': True, 'guia': guia, 'registrado': bool(picking)})
