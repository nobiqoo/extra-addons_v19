# -*- coding: utf-8 -*-

import functools
import json
import logging
import base64
import re
import time
from datetime import datetime, timezone
from http import HTTPStatus

from markupsafe import Markup

from odoo import SUPERUSER_ID, api, http
from odoo.exceptions import AccessError
from odoo.http import content_disposition, request
from odoo.tools import html2plaintext, html_sanitize

_logger = logging.getLogger(__name__)

MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024
MAX_MESSAGES = 500


def _parse_since(value):
    """Fecha ISO 8601 (con o sin zona; sin zona se toma como UTC) a datetime
    UTC sin zona, como las guarda Odoo. None si no viene o no es válida."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace('Z', '+00:00'))
    except ValueError:
        return None
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _utc(value):
    """Datetime de Odoo (UTC sin zona) a ISO 8601 con Z."""
    return value.strftime('%Y-%m-%dT%H:%M:%SZ') if value else None


def registrar_peticion(func):
    """Deja la traza de la petición en helpdesk.api.log (llave, ruta, ticket,
    código HTTP, IP y duración). Se graba en una transacción aparte para que
    quede aunque la petición termine en error."""
    @functools.wraps(func)
    def wrapper(self, *args, **kw):
        inicio = time.time()
        codigo, detalle = 500, ''
        try:
            response = func(self, *args, **kw)
            codigo = getattr(response, 'status_code', 200) or 200
            if codigo >= 400:
                try:
                    detalle = json.loads(response.get_data(as_text=True)).get('error', '')
                except Exception:
                    detalle = ''
            return response
        except Exception as e:
            detalle = str(e)
            raise
        finally:
            self._registrar_peticion(codigo, kw.get('ticket_id'), detalle,
                                     int((time.time() - inicio) * 1000))
    return wrapper


class HelpdeskApiController(http.Controller):

    def _get_api_config(self, api_key):
        """Retorna la configuración activa asociada a la API key."""
        if not api_key:
            return request.env['helpdesk.api.config']
        return request.env['helpdesk.api.config'].sudo().search([
            ('api_key', '=', api_key),
            ('active', '=', True),
        ], limit=1)

    def _registrar_peticion(self, codigo, ticket_id, detalle, duracion_ms):
        hr = request.httprequest
        llave = hr.headers.get('X-API-Key', '')
        try:
            with request.env.registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                config = env['helpdesk.api.config'].with_context(active_test=False).search(
                    [('api_key', '=', llave)], limit=1) if llave else env['helpdesk.api.config']
                ticket = (env['helpdesk.ticket'].browse(ticket_id).exists()
                          if ticket_id else env['helpdesk.ticket'])
                env['helpdesk.api.log'].create({
                    'config_id': config.id or False,
                    'user_id': config.user_id.id or False,
                    'llave_valida': bool(config and config.active),
                    # De una llave desconocida solo se guardan los últimos 4.
                    'llave_sufijo': (llave[-4:] if llave and not config else False),
                    'metodo': hr.method,
                    'ruta': hr.path,
                    'ticket_ref': ticket_id or 0,
                    'ticket_id': ticket.id or False,
                    'codigo': codigo,
                    'resultado': 'ok' if codigo < 400 else ('error' if codigo >= 500 else 'rechazada'),
                    'detalle': (detalle or '')[:250],
                    'ip': hr.remote_addr,
                    'agente': (hr.user_agent.string or '')[:250] if hr.user_agent else False,
                    'duracion_ms': duracion_ms,
                })
        except Exception:
            _logger.exception('No se pudo registrar la petición a la API de helpdesk')

    def _validate_api_key(self, api_key):
        """Valida la API key contra los registros configurados."""
        return bool(self._get_api_config(api_key))

    def _make_json_response(self, data, status=200):
        """Crea una respuesta JSON con headers apropiados."""
        body = json.dumps(data, default=str, ensure_ascii=False)
        headers = [
            ('Content-Type', 'application/json; charset=utf-8'),
            ('Cache-Control', 'no-store'),
        ]
        response = request.make_response(body, headers)
        response.status_code = status
        return response

    def _get_attachment_info(self, ticket):
        """Obtiene información de archivos adjuntos de un ticket."""
        attachments = request.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'helpdesk.ticket'),
            ('res_id', '=', ticket.id),
        ])
        return [{
            'id': att.id,
            'name': att.name,
            'mimetype': att.mimetype,
            'file_size': att.file_size,
            'type': att.type,
        } for att in attachments]

    def _get_ticket_attachment(self, ticket_id, attachment_id):
        """Obtiene un adjunto verificando que pertenezca al ticket."""
        return request.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'helpdesk.ticket'),
            ('res_id', '=', ticket_id),
            ('id', '=', attachment_id),
        ], limit=1)

    @http.route('/api/v1/helpdesk/tickets/<int:ticket_id>', type='http',
                auth='public', methods=['GET'], csrf=False)
    @registrar_peticion
    def get_ticket(self, ticket_id, **kw):
        """
        Retorna un ticket de helpdesk a partir de su ID.

        Headers requeridos:
        - X-API-Key: API key configurada en el módulo

        Respuesta:
        - id, name (título), description (contenido)
        - lista de adjuntos con su metadata
        """
        api_key = request.httprequest.headers.get('X-API-Key', '')
        if not self._validate_api_key(api_key):
            return self._make_json_response({
                'error': 'API key inválida o no proporcionada',
                'status': HTTPStatus.UNAUTHORIZED.value,
            }, status=HTTPStatus.UNAUTHORIZED.value)

        ticket = request.env['helpdesk.ticket'].sudo().browse(ticket_id).exists()
        if not ticket:
            return self._make_json_response({
                'error': 'Ticket no encontrado',
                'status': HTTPStatus.NOT_FOUND.value,
            }, status=HTTPStatus.NOT_FOUND.value)

        attachments = self._get_attachment_info(ticket)

        ticket_data = {
            'id': ticket.id,
            'name': ticket.name,
            'ticket_ref': ticket.ticket_ref,
            'description': ticket.description or '',
            'partner': {
                'id': ticket.partner_id.id,
                'name': ticket.partner_id.name,
                'email': ticket.partner_id.email,
            } if ticket.partner_id else None,
            'stage': {
                'id': ticket.stage_id.id,
                'name': ticket.stage_id.name,
            } if ticket.stage_id else None,
            'team': {
                'id': ticket.team_id.id,
                'name': ticket.team_id.name,
            } if ticket.team_id else None,
            'assigned_to': {
                'id': ticket.user_id.id,
                'name': ticket.user_id.name,
            } if ticket.user_id else None,
            'dates': {
                'create_date': ticket.create_date,
                'write_date': ticket.write_date,
                'assign_date': ticket.assign_date,
                'close_date': ticket.close_date,
            },
            'attachments': attachments,
            'attachment_count': len(attachments),
        }

        return self._make_json_response({
            'status': 'ok',
            'ticket': ticket_data,
        })

    @http.route('/api/v1/helpdesk/tickets/<int:ticket_id>/attachments/<int:attachment_id>',
                type='http', auth='public', methods=['GET'], csrf=False)
    @registrar_peticion
    def get_ticket_attachment_content(self, ticket_id, attachment_id, **kw):
        """
        Retorna el contenido de un adjunto específico de un ticket.
        Solo retorna texto plano de archivos de texto/código.
        """
        api_key = request.httprequest.headers.get('X-API-Key', '')
        if not self._validate_api_key(api_key):
            return self._make_json_response({
                'error': 'API key inválida',
            }, status=HTTPStatus.UNAUTHORIZED.value)

        attachment = self._get_ticket_attachment(ticket_id, attachment_id)

        if not attachment:
            return self._make_json_response({
                'error': 'Adjunto no encontrado',
            }, status=HTTPStatus.NOT_FOUND.value)

        # Solo retornar contenido de archivos de texto
        text_mimetypes = [
            'text/', 'application/json', 'application/xml',
            'application/javascript', 'application/python',
            'application/x-python', 'application/csv',
        ]
        is_text = any(attachment.mimetype and attachment.mimetype.startswith(m)
                      for m in text_mimetypes)

        if not is_text:
            return self._make_json_response({
                'id': attachment.id,
                'name': attachment.name,
                'mimetype': attachment.mimetype,
                'file_size': attachment.file_size,
                'content': None,
                'message': 'Archivo binario - no se puede leer como texto',
            })

        content = ''
        if attachment.datas:
            try:
                content = base64.b64decode(attachment.datas).decode('utf-8', errors='replace')
            except Exception:
                content = '[Error al decodificar contenido]'

        return self._make_json_response({
            'id': attachment.id,
            'name': attachment.name,
            'mimetype': attachment.mimetype,
            'file_size': attachment.file_size,
            'content': content,
        })

    @http.route('/api/v1/helpdesk/tickets/<int:ticket_id>/attachments/<int:attachment_id>/download',
                type='http', auth='public', methods=['GET'], csrf=False)
    @registrar_peticion
    def download_ticket_attachment(self, ticket_id, attachment_id, **kw):
        """
        Descarga el contenido binario de un adjunto específico de un ticket.

        Query params opcionales:
        - inline=1: sugiere abrir el archivo en el navegador en vez de descargarlo.
        """
        api_key = request.httprequest.headers.get('X-API-Key', '')
        if not self._validate_api_key(api_key):
            return self._make_json_response({
                'error': 'API key inválida',
            }, status=HTTPStatus.UNAUTHORIZED.value)

        attachment = self._get_ticket_attachment(ticket_id, attachment_id)
        if not attachment:
            return self._make_json_response({
                'error': 'Adjunto no encontrado',
            }, status=HTTPStatus.NOT_FOUND.value)

        if attachment.type == 'url':
            return self._make_json_response({
                'error': 'El adjunto es una URL y no contiene archivo binario',
                'id': attachment.id,
                'name': attachment.name,
                'url': attachment.url,
            }, status=HTTPStatus.BAD_REQUEST.value)

        if not attachment.datas:
            return self._make_json_response({
                'error': 'El adjunto no tiene contenido disponible',
                'id': attachment.id,
                'name': attachment.name,
            }, status=HTTPStatus.NOT_FOUND.value)

        try:
            content = base64.b64decode(attachment.datas)
        except Exception:
            return self._make_json_response({
                'error': 'Error al decodificar el adjunto',
                'id': attachment.id,
                'name': attachment.name,
            }, status=HTTPStatus.INTERNAL_SERVER_ERROR.value)

        disposition_type = 'inline' if kw.get('inline') in ('1', 'true', 'True') else 'attachment'
        headers = [
            ('Content-Type', attachment.mimetype or 'application/octet-stream'),
            ('Content-Length', str(len(content))),
            ('Content-Disposition', content_disposition(
                attachment.name or 'attachment',
                disposition_type=disposition_type,
            )),
            ('Cache-Control', 'no-store'),
        ]
        return request.make_response(content, headers)

    # ------------------------------------------------------------------ #
    # Chatter: lectura y comentarios
    # ------------------------------------------------------------------ #

    def _error(self, message, status):
        return self._make_json_response({'error': message, 'status': status.value},
                                        status=status.value)

    def _config_with_user(self):
        """La configuración de la llave y, si falta algo, la respuesta de error.

        El chatter exige un usuario asociado: se lee con sus permisos y los
        comentarios se publican a su nombre."""
        api_key = request.httprequest.headers.get('X-API-Key', '')
        config = self._get_api_config(api_key)
        if not config:
            return config, self._error('API key inválida o no proporcionada', HTTPStatus.UNAUTHORIZED)
        if not config.user_id:
            return config, self._error(
                'La API key no tiene un usuario asociado para el chatter', HTTPStatus.FORBIDDEN)
        # Odoo 19: parte de message_post toma el usuario de request.env; la
        # petición pasa a ser del usuario de la llave (no del usuario público)
        request.update_env(user=config.user_id.id)
        return config, None

    def _ticket_for(self, config, ticket_id):
        """El ticket visto con los permisos del usuario de la llave, o el error."""
        ticket = request.env(user=config.user_id.id)['helpdesk.ticket'].browse(ticket_id).exists()
        if not ticket:
            return ticket, self._error(f'Ticket {ticket_id} no encontrado', HTTPStatus.NOT_FOUND)
        try:
            ticket.check_access('read')
        except AccessError:
            return ticket, self._error(
                f'El usuario {config.user_id.name} no tiene acceso al ticket {ticket_id}',
                HTTPStatus.FORBIDDEN)
        return ticket, None

    def _has_real_content(self, html_content):
        """Si el HTML tiene texto (no solo etiquetas vacías)."""
        if not html_content:
            return False
        text = re.sub(r'<[^>]+>', '', html_content)
        return bool(re.sub(r'&nbsp;', ' ', text).strip())

    def _add_mentions(self, body, users):
        """Reemplaza cada {{mention:ID}} por la mención del usuario en el
        formato del chatter; las menciones sin marca se agregan al inicio."""
        missing = []
        for user in users:
            partner = user.partner_id
            anchor = Markup(
                '<a href="/web#model=res.partner&amp;id=%s" class="o_mail_redirect" '
                'data-oe-id="%s" data-oe-model="res.partner" target="_blank">@%s</a>'
            ) % (partner.id, partner.id, partner.name)
            token = '{{mention:%s}}' % user.id
            if token in body:
                body = body.replace(token, anchor)
            else:
                missing.append(anchor)
        if missing:
            body = Markup('<p>%s</p>') % Markup(' ').join(missing) + body
        return body

    @staticmethod
    def _tracking_field_name(tracking):
        """Nombre técnico del campo seguido (Odoo 19 ya no lo trae en el formato del chatter)."""
        return tracking.field_id.name or (tracking.field_info or {}).get('name') or 'unknown'

    def _visible_trackings(self, message, user_env):
        """Cambios de campos del mensaje que el usuario puede ver."""
        trackings = message.sudo().tracking_value_ids._filter_has_field_access(user_env)
        # Odoo 19: changedField va en fieldInfo y oldValue/newValue traen el valor directo
        return [{
            'field': self._tracking_field_name(trackings.browse(item['id'])),
            'label': item['fieldInfo']['changedField'],
            'old': item['oldValue'],
            'new': item['newValue'],
        } for item in trackings._tracking_value_format()]

    def _serialize_message(self, message, user_env):
        internal = bool(message.is_internal or message.subtype_id.internal)
        author = message.author_id
        if message.message_type == 'email':
            kind = 'correo'
        elif message.message_type == 'comment':
            kind = 'nota' if internal else 'comentario'
        else:
            kind = 'sistema'
        body = message.body or ''
        return {
            'id': message.id,
            'date': _utc(message.date),
            'kind': kind,
            'internal': internal,
            # Publicado con esta API (el asistente), no por una persona.
            'via_api': bool(message.sudo().helpdesk_api_posted),
            'author': {
                'id': author.id,
                'name': author.name or message.email_from or '',
                # Si es del equipo (usuario interno) o un externo, p. ej. el cliente.
                'internal_user': bool(author.user_ids.filtered(lambda u: not u.share)),
            } if author else {'id': None, 'name': message.email_from or '', 'internal_user': False},
            'subject': message.subject or '',
            'body_html': body,
            'body_text': html2plaintext(body).strip() if self._has_real_content(body) else '',
            'attachments': [{
                'id': att.id,
                'name': att.name,
                'mimetype': att.mimetype,
                'file_size': att.file_size,
            } for att in message.sudo().attachment_ids],
            'tracking': self._visible_trackings(message, user_env),
        }

    @http.route('/api/v1/helpdesk/tickets/<int:ticket_id>/messages', type='http',
                auth='public', methods=['GET'], csrf=False)
    @registrar_peticion
    def get_ticket_messages(self, ticket_id, **kw):
        """
        Chatter de un ticket: respuestas al cliente, notas internas, correos y
        cambios de campos, del más antiguo al más reciente.

        Se consulta con los permisos del usuario asociado a la API key: si es
        un usuario portal no ve las notas internas.

        Headers requeridos:
        - X-API-Key: API key con usuario asociado

        Query params opcionales:
        - since: fecha ISO 8601 (UTC si no trae zona); solo mensajes posteriores
        - limit: máximo de mensajes, los más recientes (default 200, máx. 500)

        Cada mensaje trae `via_api` (publicado con esta API). Los adjuntos se
        descargan con /api/v1/helpdesk/tickets/<ticket_id>/attachments/<id>/download.
        """
        config, error = self._config_with_user()
        if error:
            return error
        ticket, error = self._ticket_for(config, ticket_id)
        if error:
            return error

        since_raw = kw.get('since')
        since = _parse_since(since_raw)
        if since_raw and not since:
            return self._error('"since" debe ser una fecha ISO 8601, p. ej. 2026-11-01T00:00:00Z',
                               HTTPStatus.BAD_REQUEST)
        try:
            limit = max(1, min(int(kw.get('limit', 200)), MAX_MESSAGES))
        except (TypeError, ValueError):
            limit = 200

        domain = [
            ('model', '=', 'helpdesk.ticket'),
            ('res_id', '=', ticket.id),
            ('message_type', '!=', 'user_notification'),
        ]
        if since:
            domain.append(('date', '>', since))
        if config.user_id.share:
            domain += [('is_internal', '=', False), ('subtype_id.internal', '=', False)]
        # Ya se verificó el acceso al ticket; los mensajes se leen con sudo
        # porque el acceso al chatter se deriva del documento.
        messages = request.env['mail.message'].sudo().search(
            domain, order='date desc, id desc', limit=limit)

        user_env = request.env(user=config.user_id.id)
        result = []
        for message in reversed(messages):
            data = self._serialize_message(message, user_env)
            # Notificaciones sin contenido ("Ticket creado" sin cambios, etc.).
            if not (data['body_text'] or data['attachments'] or data['tracking']):
                continue
            result.append(data)

        return self._make_json_response({
            'status': 'ok',
            'ticket': {
                'id': ticket.id,
                'name': ticket.name,
                'ticket_ref': ticket.ticket_ref,
                'stage': {'id': ticket.stage_id.id, 'name': ticket.stage_id.name} if ticket.stage_id else None,
                'partner': {'id': ticket.partner_id.id, 'name': ticket.partner_id.name}
                if ticket.partner_id else None,
            },
            'count': len(result),
            'truncated': len(messages) == limit,
            'messages': result,
        })

    @http.route('/api/v1/helpdesk/tickets/<int:ticket_id>/messages', type='http',
                auth='public', methods=['POST'], csrf=False)
    @registrar_peticion
    def post_ticket_message(self, ticket_id, **kw):
        """
        Publica en el chatter de un ticket a nombre del usuario de la API key.

        Headers requeridos:
        - X-API-Key: API key con usuario asociado
        - Content-Type: application/json

        Body JSON:
        - body (requerido): contenido HTML
        - internal (opcional, default true): true publica una nota interna;
          false publica una respuesta que se envía a los seguidores (el cliente)
        - attachments (opcional): lista de {"name", "datas" (base64), "mimetype"}
        - mention_user_ids (opcional): IDs de usuarios a mencionar. Cada marca
          {{mention:ID}} del body se reemplaza por la mención (si no hay marca,
          la mención va al inicio) y el usuario recibe la notificación.
        """
        config, error = self._config_with_user()
        if error:
            return error

        try:
            payload = json.loads(request.httprequest.get_data(as_text=True) or '{}')
        except ValueError:
            payload = None
        if not isinstance(payload, dict) or not self._has_real_content(payload.get('body')):
            return self._error('El cuerpo debe ser JSON (Content-Type: application/json) con el '
                               'campo "body" no vacío', HTTPStatus.BAD_REQUEST)

        files = []
        for att in payload.get('attachments') or []:
            try:
                raw = base64.b64decode(att['datas'], validate=True)
            except (KeyError, TypeError, ValueError):
                return self._error('Cada adjunto debe tener "name" y "datas" en base64 válido',
                                   HTTPStatus.BAD_REQUEST)
            if len(raw) > MAX_ATTACHMENT_SIZE:
                return self._error(f'El adjunto {att.get("name")} supera el límite de 10 MB',
                                   HTTPStatus.BAD_REQUEST)
            files.append((att.get('name') or 'adjunto', att['datas'], att.get('mimetype')))

        try:
            mention_ids = [int(x) for x in payload.get('mention_user_ids') or []]
        except (TypeError, ValueError):
            mention_ids = None
        mention_users = request.env['res.users'].sudo().browse(mention_ids or []).exists()
        if mention_ids is None or len(mention_users) != len(set(mention_ids)):
            return self._error('"mention_user_ids" debe ser una lista de IDs de usuarios existentes',
                               HTTPStatus.BAD_REQUEST)

        ticket, error = self._ticket_for(config, ticket_id)
        if error:
            return error

        internal = payload.get('internal', True) is not False
        try:
            attachment_ids = []
            for name, datas, mimetype in files:
                vals = {'name': name, 'datas': datas, 'res_model': 'helpdesk.ticket', 'res_id': ticket.id}
                if mimetype:
                    vals['mimetype'] = mimetype
                attachment_ids.append(ticket.env['ir.attachment'].create(vals).id)
            message = ticket.message_post(
                body=self._add_mentions(Markup(html_sanitize(payload['body'])), mention_users),
                message_type='comment',
                subtype_xmlid='mail.mt_note' if internal else 'mail.mt_comment',
                attachment_ids=attachment_ids,
                partner_ids=mention_users.partner_id.ids,
            )
            message.sudo().helpdesk_api_posted = True
        except AccessError:
            request.env.cr.rollback()
            return self._error(
                f'El usuario {config.user_id.name} no tiene acceso para comentar el ticket {ticket_id}',
                HTTPStatus.FORBIDDEN)

        return self._make_json_response({
            'status': 'ok',
            'message_id': message.id,
            'author': config.user_id.name,
            'internal': internal,
            'attachment_ids': attachment_ids,
        }, status=HTTPStatus.CREATED.value)
