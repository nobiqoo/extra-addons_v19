# -*- coding: utf-8 -*-

import functools
import json
import logging
import re
import base64
import time
from datetime import datetime, timedelta, timezone
from http import HTTPStatus

from markupsafe import Markup

from odoo import SUPERUSER_ID, api, http
from odoo.exceptions import AccessError
from odoo.http import content_disposition, request
from odoo.tools import html2plaintext, html_sanitize

_logger = logging.getLogger(__name__)

MAX_ATTACHMENT_SIZE = 10 * 1024 * 1024
MAX_MESSAGES = 500
# Etapa a la que pasan las tareas que el cliente o el consultor devuelven.
DEFAULT_RETURNED_STAGE = 'Devuelt'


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
    """Deja la traza de la petición en task.api.log (llave, ruta, tarea,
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
            self._registrar_peticion(codigo, kw.get('task_id'), detalle,
                                     int((time.time() - inicio) * 1000))
    return wrapper


class TaskApiController(http.Controller):

    def _get_api_config(self, api_key):
        """Retorna la configuración activa asociada a la API key."""
        if not api_key:
            return request.env['task.api.config']
        return request.env['task.api.config'].sudo().search([
            ('api_key', '=', api_key),
            ('active', '=', True),
        ], limit=1)

    def _registrar_peticion(self, codigo, task_id, detalle, duracion_ms):
        hr = request.httprequest
        llave = hr.headers.get('X-API-Key', '')
        try:
            with request.env.registry.cursor() as cr:
                env = api.Environment(cr, SUPERUSER_ID, {})
                config = env['task.api.config'].with_context(active_test=False).search(
                    [('api_key', '=', llave)], limit=1) if llave else env['task.api.config']
                tarea = env['project.task'].browse(task_id).exists() if task_id else env['project.task']
                env['task.api.log'].create({
                    'config_id': config.id or False,
                    'user_id': config.user_id.id or False,
                    'llave_valida': bool(config and config.active),
                    # De una llave desconocida solo se guardan los últimos 4.
                    'llave_sufijo': (llave[-4:] if llave and not config else False),
                    'metodo': hr.method,
                    'ruta': hr.path,
                    'task_ref': task_id or 0,
                    'task_id': tarea.id or False,
                    'codigo': codigo,
                    'resultado': 'ok' if codigo < 400 else ('error' if codigo >= 500 else 'rechazada'),
                    'detalle': (detalle or '')[:250],
                    'ip': hr.remote_addr,
                    'agente': (hr.user_agent.string or '')[:250] if hr.user_agent else False,
                    'duracion_ms': duracion_ms,
                })
        except Exception:
            _logger.exception('No se pudo registrar la petición a la API de tareas')

    def _validate_api_key(self, api_key):
        """Valida la API key contra los registros configurados."""
        return bool(self._get_api_config(api_key))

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

    def _has_real_content(self, html_content):
        """Verifica que el campo HTML tenga contenido real (no solo tags vacías de Odoo)."""
        if not html_content:
            return False
        text = re.sub(r'<[^>]+>', '', html_content)
        text = re.sub(r'&nbsp;', ' ', text)
        text = text.strip()
        return len(text) > 0

    def _get_attachment_info(self, task):
        """Obtiene información de archivos adjuntos de una tarea."""
        attachments = request.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'project.task'),
            ('res_id', '=', task.id),
        ])
        return [{
            'id': att.id,
            'name': att.name,
            'mimetype': att.mimetype,
            'file_size': att.file_size,
            'type': att.type,
        } for att in attachments]

    def _get_task_attachment(self, task_id, attachment_id):
        """Obtiene un adjunto verificando que pertenezca a la tarea."""
        return request.env['ir.attachment'].sudo().search([
            ('res_model', '=', 'project.task'),
            ('res_id', '=', task_id),
            ('id', '=', attachment_id),
        ], limit=1)

    def _serialize_task(self, task):
        """Serializa una tarea de proyecto al formato JSON de la API."""
        attachments = self._get_attachment_info(task)
        return {
            'id': task.id,
            # Número de la tarea (PT13886). Lo pone project_task_code; sin ese
            # módulo instalado el campo no existe y se devuelve vacío.
            'code': (task.code or '') if 'code' in task._fields else '',
            'name': task.name,
            'description': task.description or '',
            'project': {
                'id': task.project_id.id,
                'name': task.project_id.name,
            } if task.project_id else None,
            'partner': {
                'id': task.project_id.partner_id.id,
                'name': task.project_id.partner_id.name,
            } if task.project_id and task.project_id.partner_id else None,
            'stage': {
                'id': task.stage_id.id,
                'name': task.stage_id.name,
            } if task.stage_id else None,
            'assigned_to': [{
                'id': u.id,
                'name': u.name,
            } for u in task.user_ids] if task.user_ids else [],
            'tags': [t.name for t in task.tag_ids],
            'priority': task.priority,
            'date_deadline': task.date_deadline,
            'create_date': task.create_date,
            'planned_hours': task.planned_hours if hasattr(task, 'planned_hours') else 0,
            'attachments': attachments,
            'attachment_count': len(attachments),
            'url': f'/odoo/project/{task.project_id.id}/tasks/{task.id}' if task.project_id else f'/odoo/action-project.action_view_task/{task.id}',
        }

    @http.route('/api/v1/tasks/dev-pending', type='http', auth='public',
                methods=['GET'], csrf=False)
    @registrar_peticion
    def get_dev_pending_tasks(self, **kw):
        """
        Retorna tareas de desarrollo pendientes de planificar.
        
        Criterios:
        - stage_id.name == 'Por planificar'
        - tag_ids contiene un tag llamado 'Desarrollo'
        - description tiene contenido real (no solo HTML vacío)
        
        Headers requeridos:
        - X-API-Key: API key configurada en el módulo
        
        Query params opcionales:
        - project_id: Filtrar por ID de proyecto
        - limit: Límite de resultados (default: 100)
        """
        api_key = request.httprequest.headers.get('X-API-Key', '')
        if not self._validate_api_key(api_key):
            return self._make_json_response({
                'error': 'API key inválida o no proporcionada',
                'status': HTTPStatus.UNAUTHORIZED.value,
            }, status=HTTPStatus.UNAUTHORIZED.value)

        # Parámetros opcionales
        project_id = kw.get('project_id')
        limit = min(int(kw.get('limit', 100)), 500)

        # Buscar el tag "Desarrollo"
        dev_tag = request.env['project.tags'].sudo().search([
            ('name', '=', 'DESARROLLO'),
        ], limit=1)

        if not dev_tag:
            return self._make_json_response({
                'error': 'No se encontró el tag "DESARROLLO" en el sistema',
                'status': HTTPStatus.NOT_FOUND.value,
                'tasks': [],
            }, status=HTTPStatus.OK.value)

        # Construir dominio de búsqueda
        domain = [
            ('stage_id.name', '=', 'Por planificar'),
            ('tag_ids', 'in', dev_tag.ids),
        ]

        if project_id:
            domain.append(('project_id', '=', int(project_id)))

        tasks = request.env['project.task'].sudo().search(
            domain, limit=limit, order='create_date desc'
        )

        # Filtrar tareas con descripción real
        result_tasks = []
        for task in tasks:
            if not self._has_real_content(task.description):
                continue
            result_tasks.append(self._serialize_task(task))

        return self._make_json_response({
            'status': 'ok',
            'count': len(result_tasks),
            'tasks': result_tasks,
        })

    @http.route('/api/v1/tasks/<int:task_id>', type='http', auth='public',
                methods=['GET'], csrf=False)
    @registrar_peticion
    def get_task_by_id(self, task_id, **kw):
        """
        Retorna el detalle de una tarea de proyecto por su ID,
        sin importar la etapa en la que se encuentre.

        Headers requeridos:
        - X-API-Key: API key configurada en el módulo
        """
        api_key = request.httprequest.headers.get('X-API-Key', '')
        if not self._validate_api_key(api_key):
            return self._make_json_response({
                'error': 'API key inválida o no proporcionada',
                'status': HTTPStatus.UNAUTHORIZED.value,
            }, status=HTTPStatus.UNAUTHORIZED.value)

        task = request.env['project.task'].sudo().browse(task_id).exists()
        if not task:
            return self._make_json_response({
                'error': f'Tarea {task_id} no encontrada',
                'status': HTTPStatus.NOT_FOUND.value,
            }, status=HTTPStatus.NOT_FOUND.value)

        return self._make_json_response({
            'status': 'ok',
            'task': self._serialize_task(task),
        })

    @http.route('/api/v1/tasks/<int:task_id>/attachments/<int:attachment_id>',
                type='http', auth='public', methods=['GET'], csrf=False)
    @registrar_peticion
    def get_task_attachment_content(self, task_id, attachment_id, **kw):
        """
        Retorna el contenido de un adjunto específico de una tarea.
        Solo retorna texto plano de archivos de texto/código.
        """
        api_key = request.httprequest.headers.get('X-API-Key', '')
        if not self._validate_api_key(api_key):
            return self._make_json_response({
                'error': 'API key inválida',
            }, status=HTTPStatus.UNAUTHORIZED.value)

        attachment = self._get_task_attachment(task_id, attachment_id)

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

    @http.route('/api/v1/tasks/<int:task_id>/attachments/<int:attachment_id>/download',
                type='http', auth='public', methods=['GET'], csrf=False)
    @registrar_peticion
    def download_task_attachment(self, task_id, attachment_id, **kw):
        """
        Descarga el contenido binario de un adjunto específico de una tarea.

        Query params opcionales:
        - inline=1: sugiere abrir el archivo en el navegador en vez de descargarlo.
        """
        api_key = request.httprequest.headers.get('X-API-Key', '')
        if not self._validate_api_key(api_key):
            return self._make_json_response({
                'error': 'API key inválida',
            }, status=HTTPStatus.UNAUTHORIZED.value)

        attachment = self._get_task_attachment(task_id, attachment_id)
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

    @http.route('/api/v1/tasks/<int:task_id>/messages', type='http', auth='public',
                methods=['POST'], csrf=False)
    @registrar_peticion
    def post_task_message(self, task_id, **kw):
        """
        Publica un comentario en el chatter de una tarea a nombre del usuario
        asociado a la API key.

        Headers requeridos:
        - X-API-Key: API key configurada en el módulo, con usuario asociado
        - Content-Type: application/json

        Body JSON:
        - body (requerido): contenido HTML del comentario
        - internal (opcional, default true): true publica una nota interna;
          false publica un mensaje que se notifica a los seguidores
        - attachments (opcional): lista de {"name", "datas" (base64), "mimetype"}
        - mention_user_ids (opcional): IDs de usuarios a mencionar. Cada marca
          {{mention:ID}} del body se reemplaza por la mención del usuario (si no
          hay marca, la mención se agrega al inicio) y el usuario recibe la
          notificación.
        """
        config = self._get_api_config(request.httprequest.headers.get('X-API-Key', ''))
        if not config:
            return self._make_json_response({
                'error': 'API key inválida o no proporcionada',
                'status': HTTPStatus.UNAUTHORIZED.value,
            }, status=HTTPStatus.UNAUTHORIZED.value)
        if not config.user_id:
            return self._make_json_response({
                'error': 'La API key no tiene un usuario asociado para publicar comentarios',
                'status': HTTPStatus.FORBIDDEN.value,
            }, status=HTTPStatus.FORBIDDEN.value)

        try:
            payload = json.loads(request.httprequest.get_data(as_text=True) or '{}')
        except ValueError:
            payload = None
        if not isinstance(payload, dict) or not self._has_real_content(payload.get('body')):
            return self._make_json_response({
                'error': 'El cuerpo debe ser JSON (Content-Type: application/json) con el campo "body" no vacío',
                'status': HTTPStatus.BAD_REQUEST.value,
            }, status=HTTPStatus.BAD_REQUEST.value)

        attachments = payload.get('attachments') or []
        files = []
        for att in attachments:
            try:
                raw = base64.b64decode(att['datas'], validate=True)
            except (KeyError, TypeError, ValueError):
                return self._make_json_response({
                    'error': 'Cada adjunto debe tener "name" y "datas" en base64 válido',
                    'status': HTTPStatus.BAD_REQUEST.value,
                }, status=HTTPStatus.BAD_REQUEST.value)
            if len(raw) > MAX_ATTACHMENT_SIZE:
                return self._make_json_response({
                    'error': f'El adjunto {att.get("name")} supera el límite de 10 MB',
                    'status': HTTPStatus.BAD_REQUEST.value,
                }, status=HTTPStatus.BAD_REQUEST.value)
            files.append((att.get('name') or 'adjunto', att['datas'], att.get('mimetype')))

        try:
            mention_ids = [int(x) for x in payload.get('mention_user_ids') or []]
        except (TypeError, ValueError):
            mention_ids = None
        mention_users = request.env['res.users'].sudo().browse(mention_ids or []).exists()
        if mention_ids is None or len(mention_users) != len(set(mention_ids)):
            return self._make_json_response({
                'error': '"mention_user_ids" debe ser una lista de IDs de usuarios existentes',
                'status': HTTPStatus.BAD_REQUEST.value,
            }, status=HTTPStatus.BAD_REQUEST.value)

        env = request.env(user=config.user_id.id)
        task = env['project.task'].browse(task_id).exists()
        if not task:
            return self._make_json_response({
                'error': f'Tarea {task_id} no encontrada',
                'status': HTTPStatus.NOT_FOUND.value,
            }, status=HTTPStatus.NOT_FOUND.value)

        try:
            attachment_ids = []
            for name, datas, mimetype in files:
                vals = {'name': name, 'datas': datas, 'res_model': 'project.task', 'res_id': task.id}
                if mimetype:
                    vals['mimetype'] = mimetype
                attachment_ids.append(env['ir.attachment'].create(vals).id)
            internal = payload.get('internal', True) is not False
            message = task.message_post(
                body=self._add_mentions(Markup(html_sanitize(payload['body'])), mention_users),
                message_type='comment',
                subtype_xmlid='mail.mt_note' if internal else 'mail.mt_comment',
                attachment_ids=attachment_ids,
                partner_ids=mention_users.partner_id.ids,
            )
        except AccessError:
            request.env.cr.rollback()
            return self._make_json_response({
                'error': f'El usuario {config.user_id.name} no tiene acceso para comentar la tarea {task_id}',
                'status': HTTPStatus.FORBIDDEN.value,
            }, status=HTTPStatus.FORBIDDEN.value)

        return self._make_json_response({
            'status': 'ok',
            'message_id': message.id,
            'author': config.user_id.name,
            'internal': internal,
            'attachment_ids': attachment_ids,
        }, status=HTTPStatus.CREATED.value)

    # ------------------------------------------------------------------ #
    # Lectura del chatter y de las devoluciones
    # ------------------------------------------------------------------ #

    def _config_with_user(self):
        """La configuración de la llave y, si falta algo, la respuesta de error.

        Leer el chatter exige un usuario asociado: todo se consulta con sus
        permisos, así una llave solo ve lo que su usuario ve en Odoo."""
        config = self._get_api_config(request.httprequest.headers.get('X-API-Key', ''))
        if not config:
            return config, self._make_json_response({
                'error': 'API key inválida o no proporcionada',
                'status': HTTPStatus.UNAUTHORIZED.value,
            }, status=HTTPStatus.UNAUTHORIZED.value)
        if not config.user_id:
            return config, self._make_json_response({
                'error': 'La API key no tiene un usuario asociado para leer el chatter',
                'status': HTTPStatus.FORBIDDEN.value,
            }, status=HTTPStatus.FORBIDDEN.value)
        # Odoo 19: parte de message_post toma el usuario de request.env; la
        # petición pasa a ser del usuario de la llave (no del usuario público)
        request.update_env(user=config.user_id.id)
        return config, None

    @staticmethod
    def _tracking_field_name(tracking):
        """Nombre técnico del campo seguido (Odoo 19 ya no lo trae en el formato del chatter)."""
        return tracking.field_id.name or (tracking.field_info or {}).get('name') or 'unknown'

    def _visible_trackings(self, message, user_env):
        """Cambios de campos del mensaje que el usuario puede ver, formateados
        como los muestra el chatter."""
        trackings = message.sudo().tracking_value_ids._filter_has_field_access(user_env)
        result = []
        # Odoo 19: changedField/fieldType van en fieldInfo y oldValue/newValue traen el valor directo
        for item in trackings._tracking_value_format():
            tracking = trackings.browse(item['id'])
            entry = {
                'field': self._tracking_field_name(tracking),
                'label': item['fieldInfo']['changedField'],
                'old': item['oldValue'],
                'new': item['newValue'],
            }
            if item['fieldInfo']['fieldType'] == 'many2one':
                entry['old_id'] = tracking.old_value_integer or None
                entry['new_id'] = tracking.new_value_integer or None
            result.append(entry)
        return result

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

    @http.route('/api/v1/tasks/<int:task_id>/messages', type='http', auth='public',
                methods=['GET'], csrf=False)
    @registrar_peticion
    def get_task_messages(self, task_id, **kw):
        """
        Chatter de una tarea: comentarios, notas internas, correos y cambios de
        campos (etapa, asignados…), del más antiguo al más reciente, más el
        historial de etapas.

        Se consulta con los permisos del usuario asociado a la API key: si es
        un usuario portal no ve las notas internas.

        Headers requeridos:
        - X-API-Key: API key con usuario asociado

        Query params opcionales:
        - since: fecha ISO 8601 (UTC si no trae zona); solo mensajes posteriores
        - limit: máximo de mensajes, los más recientes (default 200, máx. 500)

        Los adjuntos de cada mensaje se descargan con
        /api/v1/tasks/<task_id>/attachments/<attachment_id>/download.
        """
        config, error = self._config_with_user()
        if error:
            return error

        user_env = request.env(user=config.user_id.id)
        task = user_env['project.task'].browse(task_id).exists()
        if not task:
            return self._make_json_response({
                'error': f'Tarea {task_id} no encontrada',
                'status': HTTPStatus.NOT_FOUND.value,
            }, status=HTTPStatus.NOT_FOUND.value)
        try:
            task.check_access('read')
        except AccessError:
            return self._make_json_response({
                'error': f'El usuario {config.user_id.name} no tiene acceso a la tarea {task_id}',
                'status': HTTPStatus.FORBIDDEN.value,
            }, status=HTTPStatus.FORBIDDEN.value)

        since_raw = kw.get('since')
        since = _parse_since(since_raw)
        if since_raw and not since:
            return self._make_json_response({
                'error': '"since" debe ser una fecha ISO 8601, p. ej. 2026-11-01T00:00:00Z',
                'status': HTTPStatus.BAD_REQUEST.value,
            }, status=HTTPStatus.BAD_REQUEST.value)
        try:
            limit = max(1, min(int(kw.get('limit', 200)), MAX_MESSAGES))
        except (TypeError, ValueError):
            limit = 200

        domain = [
            ('model', '=', 'project.task'),
            ('res_id', '=', task.id),
            ('message_type', '!=', 'user_notification'),
        ]
        if since:
            domain.append(('date', '>', since))
        if config.user_id.share:
            domain += [('is_internal', '=', False), ('subtype_id.internal', '=', False)]
        # Ya se verificó el acceso a la tarea; los mensajes se leen con sudo
        # porque el acceso al chatter se deriva del documento.
        messages = request.env['mail.message'].sudo().search(
            domain, order='date desc, id desc', limit=limit)

        result = []
        for message in reversed(messages):
            data = self._serialize_message(message, user_env)
            # Notificaciones sin contenido ("Tarea creada" sin cambios, etc.).
            if not (data['body_text'] or data['attachments'] or data['tracking']):
                continue
            result.append(data)

        stage_history = [{
            'date': m['date'],
            'author': m['author']['name'],
            'from': t['old'],
            'from_id': t.get('old_id'),
            'to': t['new'],
            'to_id': t.get('new_id'),
        } for m in result for t in m['tracking'] if t['field'] == 'stage_id']

        return self._make_json_response({
            'status': 'ok',
            'task': {
                'id': task.id,
                'name': task.name,
                'stage': {'id': task.stage_id.id, 'name': task.stage_id.name} if task.stage_id else None,
            },
            'count': len(result),
            'truncated': len(messages) == limit,
            'messages': result,
            'stage_history': stage_history,
        })

    @http.route('/api/v1/tasks/returned', type='http', auth='public',
                methods=['GET'], csrf=False)
    @registrar_peticion
    def get_returned_tasks(self, **kw):
        """
        Tareas que pasaron a la etapa de devolución desde una fecha: cada vez
        que una tarea entra a esa etapa es un evento (una tarea devuelta dos
        veces sale dos veces).

        Headers requeridos:
        - X-API-Key: API key con usuario asociado

        Query params opcionales:
        - since: fecha ISO 8601 (UTC si no trae zona); default, hace 7 días
        - stage: nombre de la etapa (búsqueda parcial, sin distinguir
          mayúsculas); default "Devuelt" (Devuelto, Devuelta, Devueltas…)
        - limit: máximo de eventos, los más antiguos primero (default 100, máx. 500)

        Solo salen tareas que el usuario de la llave puede ver.
        """
        config, error = self._config_with_user()
        if error:
            return error

        since_raw = kw.get('since')
        since = _parse_since(since_raw)
        if since_raw and not since:
            return self._make_json_response({
                'error': '"since" debe ser una fecha ISO 8601, p. ej. 2026-11-01T00:00:00Z',
                'status': HTTPStatus.BAD_REQUEST.value,
            }, status=HTTPStatus.BAD_REQUEST.value)
        since = since or (datetime.utcnow() - timedelta(days=7))
        stage_name = (kw.get('stage') or DEFAULT_RETURNED_STAGE).strip()
        try:
            limit = max(1, min(int(kw.get('limit', 100)), MAX_MESSAGES))
        except (TypeError, ValueError):
            limit = 100

        stages = request.env['project.task.type'].sudo().with_context(active_test=False).search(
            [('name', 'ilike', stage_name)])
        if not stages:
            return self._make_json_response({
                'error': f'No hay ninguna etapa que contenga "{stage_name}"',
                'status': HTTPStatus.NOT_FOUND.value,
                'events': [],
            }, status=HTTPStatus.NOT_FOUND.value)

        stage_field = request.env['ir.model.fields'].sudo()._get('project.task', 'stage_id')
        trackings = request.env['mail.tracking.value'].sudo().search([
            ('field_id', '=', stage_field.id),
            ('new_value_integer', 'in', stages.ids),
            ('mail_message_id.model', '=', 'project.task'),
            ('mail_message_id.date', '>', since),
        ], order='id asc', limit=limit)

        user_env = request.env(user=config.user_id.id)
        task_ids = list({t.mail_message_id.res_id for t in trackings})
        visible = {t.id: t for t in user_env['project.task'].search([('id', 'in', task_ids)])}

        events = []
        for tracking in trackings.sorted(lambda t: (t.mail_message_id.date, t.id)):
            message = tracking.mail_message_id
            task = visible.get(message.res_id)
            if not task:
                continue
            events.append({
                'task_id': task.id,
                'returned_at': _utc(message.date),
                'returned_by': message.author_id.name or '',
                'message_id': message.id,
                'from_stage': tracking.old_value_char or '',
                'to_stage': tracking.new_value_char or '',
                # Si sigue devuelta o ya la movieron de ahí.
                'still_returned': task.stage_id.id in stages.ids,
                'task': self._serialize_task(task.sudo()),
            })

        return self._make_json_response({
            'status': 'ok',
            'since': _utc(since),
            'stages': [{'id': s.id, 'name': s.name} for s in stages],
            'count': len(events),
            'truncated': len(trackings) == limit,
            'events': events,
        })
