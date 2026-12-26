# -*- coding: utf-8 -*-
"""API REST de la app de fuerza de campo (/ff/api/v1).

Los usuarios de campo no tienen usuario de Odoo: se identifican con un token propio del
módulo y todo lo que registran entra con el usuario público, sellado con el usuario de
campo que lo originó.
"""
import base64
import functools
import logging

from odoo import _, fields, http
from odoo.exceptions import UserError
from odoo.http import request

from ..models.ff_field_user import FfLoginError

_logger = logging.getLogger(__name__)

API = '/ff/api/v1'
MAX_PHOTO_BYTES = 8 * 1024 * 1024
# Códigos de error de acceso -> estado HTTP
ACCESS_STATUS = {
    'invalid_credentials': 401,
    'invalid_token': 401,
    'user_inactive': 403,
    'user_locked': 423,
}


def _json(data, status=200, headers=None):
    return request.make_json_response(data, status=status, headers=headers)


def _error(status, code, message, details=None):
    return _json({'code': code, 'message': message, 'details': details or {}}, status=status)


def api_route(path, methods, authenticated=True):
    """Ruta de la API: entorno del usuario público, token Bearer y errores en JSON."""
    def decorator(func):
        # cors: la app empaquetada (Android / iOS) llama desde otro origen. La API no usa
        # cookies: solo vale el token Bearer, así que abrir el origen no da acceso a nada más.
        @http.route(API + path, type='http', auth='public', methods=methods, csrf=False,
                    save_session=False, cors='*')
        @functools.wraps(func)
        def wrapper(self, **kwargs):
            public_user = request.env.ref('base.public_user')
            env = request.env(user=public_user.id, su=True)
            try:
                field_user = env['ff.field.user']
                if authenticated:
                    header = request.httprequest.headers.get('Authorization', '')
                    token = header[7:].strip() if header.lower().startswith('bearer ') else ''
                    field_user = env['ff.token']._authenticate(token).field_user_id
                return func(self, env, field_user, **kwargs)
            except FfLoginError as exc:
                return _error(ACCESS_STATUS.get(exc.code, 401), exc.code, exc.app_message)
            except UserError as exc:
                return _error(422, 'rejected', str(exc.args[0]) if exc.args else str(exc))
        return wrapper
    return decorator


def _body():
    try:
        data = request.get_json_data()
    except Exception:  # noqa: BLE001 - cuerpo vacío o que no es JSON
        data = None
    return data if isinstance(data, dict) else {}


class FieldForceApi(http.Controller):

    @api_route('/auth/login', ['POST'], authenticated=False)
    def login(self, env, _field_user, **kwargs):
        body = _body()
        field_user, token = env['ff.field.user']._ff_login(
            body.get('document'), str(body.get('pin') or ''), body.get('device'))
        return _json({
            'token': token,
            'profile': {
                'id': field_user.id,
                'name': field_user.name,
                'role': field_user.role,
            },
            'server_time': env['ff.sync.record']._iso(fields.Datetime.now()),
        })

    @api_route('/app/ticket', ['POST'])
    def app_ticket(self, env, field_user, **kwargs):
        """Versión publicada de la app (Android e iPhone) y un enlace de descarga de cada una
        que vence en minutos. Pide sesión: la app y el archivo no se ofrecen a quien no se ha
        identificado."""
        Release = env['ff.app.release']
        result = {}
        for platform in ('android', 'ios'):
            info = Release._release_info(platform)
            if info:
                info['download'] = Release._download_url(field_user, platform)
            result[platform] = info
        return _json(result)

    @api_route('/auth/logout', ['POST'])
    def logout(self, env, field_user, **kwargs):
        header = request.httprequest.headers.get('Authorization', '')
        token = env['ff.token'].search([('token_hash', '=', env['ff.token']._hash(header[7:].strip()))])
        token.write({'active': False})
        return _json({'status': 'ok'})

    @api_route('/sync/pull', ['GET'])
    def pull(self, env, field_user, **kwargs):
        Sync = env['ff.sync.record']
        snapshot, digest = Sync._build_snapshot(field_user)
        headers = {'ETag': '"%s"' % digest, 'Cache-Control': 'no-store'}
        # La huella conocida llega como parámetro (la app) o como cabecera estándar.
        known = (kwargs.get('etag') or request.httprequest.headers.get('If-None-Match') or '').strip('"')
        if known and known == digest:
            if kwargs.get('etag'):
                return _json({'unchanged': True, 'server_time': Sync._iso(fields.Datetime.now())}, headers=headers)
            return request.make_response('', headers=list(headers.items()), status=304)
        snapshot['etag'] = digest
        snapshot['server_time'] = Sync._iso(fields.Datetime.now())
        return _json(snapshot, headers=headers)

    @api_route('/sync/push', ['POST'])
    def push(self, env, field_user, **kwargs):
        body = _body()
        records = body.get('records')
        if not isinstance(records, list):
            return _error(400, 'bad_request', _("El envío no trae registros."))
        Sync = env['ff.sync.record']
        results = Sync._process_batch(field_user, records, body.get('sent_at'))
        return _json({'results': results, 'server_time': Sync._iso(fields.Datetime.now())})

    @api_route('/attachments', ['POST'])
    def attachments(self, env, field_user, **kwargs):
        upload = request.httprequest.files.get('file')
        if not upload:
            return _error(400, 'bad_request', _("El envío no trae la foto."))
        content = upload.read(MAX_PHOTO_BYTES + 1)
        if len(content) > MAX_PHOTO_BYTES:
            return _error(413, 'too_large', _("La foto supera el tamaño máximo permitido."))
        form = request.httprequest.form
        status = env['ff.sync.record']._store_photo(
            field_user, form.get('uuid'), form.get('visit_id'), form.get('stage'),
            base64.b64encode(content),
            {
                'lat': form.get('lat'),
                'lng': form.get('lng'),
                'taken_at': form.get('taken_at'),
                'from_gallery': form.get('from_gallery') in ('1', 'true'),
            })
        return _json({'status': status})
