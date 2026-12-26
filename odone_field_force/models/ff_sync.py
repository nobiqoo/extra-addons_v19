# -*- coding: utf-8 -*-
"""Sincronización con la app: recepción de registros (push) y jornada descargable (pull)."""
import hashlib
import json
import logging
import re
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, MissingError, UserError, ValidationError

from .ff_tools import (
    DEFAULT_POLICY_TEXT, get_param, parse_app_datetime, parse_coordinate,
)

_logger = logging.getLogger(__name__)

UUID_RE = re.compile(r'^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$', re.I)
MAX_BATCH = 200
MAX_PRODUCTS = 3000

RECORD_TYPES = [
    ('consent', 'Autorización de datos'),
    ('workday_start', 'Inicio de jornada'),
    ('workday_end', 'Fin de jornada'),
    ('checkin', 'Check-in'),
    ('answers', 'Checklist'),
    ('stockouts', 'Agotados'),
    ('checkout', 'Check-out'),
    ('not_done', 'Visita no realizada'),
]


class FfSyncRecord(models.Model):
    _name = 'ff.sync.record'
    _description = 'Registro recibido de la app'
    _order = 'id desc'

    uuid = fields.Char(string='UUID', required=True, index=True, readonly=True)
    record_type = fields.Selection(RECORD_TYPES, string='Tipo', readonly=True)
    field_user_id = fields.Many2one('ff.field.user', string='Usuario de campo', readonly=True, ondelete='cascade')
    visit_id = fields.Many2one('ff.visit', string='Visita', readonly=True, ondelete='set null')
    device_time = fields.Datetime(string='Hora del teléfono', readonly=True)
    received_at = fields.Datetime(string='Recibido', readonly=True)
    state = fields.Selection([
        ('accepted', 'Aceptado'),
        ('rejected', 'Rechazado'),
    ], string='Resultado', readonly=True)
    error = fields.Char(string='Motivo del rechazo', readonly=True)
    payload = fields.Json(string='Datos recibidos', readonly=True)

    _uuid_uniq = models.Constraint('unique(uuid)', 'El registro ya fue recibido.')

    # ------------------------------------------------------------------
    # PUSH
    # ------------------------------------------------------------------
    @api.model
    def _process_batch(self, field_user, records, sent_at=None):
        """Procesa un lote en orden. Devuelve un resultado por registro:
        accepted, duplicate o rejected (con mensaje)."""
        now = fields.Datetime.now()
        skew = None
        if sent_at:
            try:
                skew = int((now - parse_app_datetime(sent_at)).total_seconds())
            except ValidationError:
                skew = None

        results = []
        touched_visits = self.env['ff.visit']
        for item in (records or [])[:MAX_BATCH]:
            uuid = str(item.get('uuid') or '').lower() if isinstance(item, dict) else ''
            if not UUID_RE.match(uuid):
                results.append({'uuid': uuid, 'status': 'rejected',
                                'message': _("El registro no trae un identificador válido.")})
                continue
            log = self.search([('uuid', '=', uuid)], limit=1)
            if log and log.state == 'accepted':
                results.append({'uuid': uuid, 'status': 'duplicate'})
                continue
            if log and log.field_user_id != field_user:
                results.append({'uuid': uuid, 'status': 'rejected',
                                'message': _("El identificador pertenece a otro usuario.")})
                continue

            record_type = item.get('type')
            visit = self.env['ff.visit']
            error = False
            try:
                with self.env.cr.savepoint():
                    visit = self._dispatch(field_user, record_type, item, skew)
            except (UserError, AccessError, MissingError) as exc:
                error = str(exc.args[0]) if exc.args else str(exc)
            except Exception:  # noqa: BLE001 - un registro malo no puede bloquear la cola
                _logger.exception("Fuerza de campo: error procesando el registro %s (%s)", uuid, record_type)
                error = _("Error interno al procesar el registro. Avise al administrador.")

            vals = {
                'uuid': uuid,
                'record_type': record_type if record_type in dict(RECORD_TYPES) else False,
                'field_user_id': field_user.id,
                'visit_id': visit.id if not error else False,
                'device_time': self._safe_datetime(item.get('time')),
                'received_at': now,
                'state': 'rejected' if error else 'accepted',
                'error': (error or '')[:250] or False,
                'payload': item,
            }
            if log:
                log.write(vals)
            else:
                self.create(vals)
            if error:
                results.append({'uuid': uuid, 'status': 'rejected', 'message': error})
            else:
                results.append({'uuid': uuid, 'status': 'accepted'})
                touched_visits |= visit

        for visit in touched_visits.filtered(lambda v: v.state == 'done'):
            self.env['ff.replenishment']._generate_for_visit(visit)
        field_user.last_sync = now
        return results

    @api.model
    def _safe_datetime(self, value):
        try:
            return parse_app_datetime(value)
        except ValidationError:
            return False

    @api.model
    def _dispatch(self, field_user, record_type, item, skew):
        handler = getattr(self, '_handle_%s' % record_type, None) if record_type in dict(RECORD_TYPES) else None
        if not handler:
            raise ValidationError(_("Tipo de registro desconocido: %s", record_type))
        data = item.get('data')
        if not isinstance(data, dict):
            raise ValidationError(_("El registro no trae datos."))
        return handler(field_user, item, data, skew) or self.env['ff.visit']

    @api.model
    def _get_visit(self, field_user, data, allowed_states, state_message):
        try:
            visit_id = int(data.get('visit_id'))
        except (TypeError, ValueError):
            raise ValidationError(_("El registro no indica la visita."))
        visit = self.env['ff.visit'].browse(visit_id).exists()
        if not visit:
            raise ValidationError(_("La visita ya no existe en Odoo."))
        if visit.field_user_id != field_user:
            raise ValidationError(_("La visita fue reasignada a otra persona."))
        if visit.state not in allowed_states:
            raise ValidationError(state_message)
        return visit

    @api.model
    def _check_clock(self, visit, skew):
        """Marca la visita si el reloj del teléfono difiere del servidor más de lo permitido."""
        if skew is None:
            return
        limit = get_param(self.env, 'max_clock_skew_min') * 60
        if abs(skew) > limit:
            visit.clock_skew_s = skew
            visit._flag_suspicious(_("Reloj del teléfono desfasado %s min", round(abs(skew) / 60)))

    # -- manejadores por tipo ------------------------------------------------
    @api.model
    def _handle_consent(self, field_user, item, data, skew):
        version = str(data.get('policy_version') or '').strip()
        if not version:
            raise ValidationError(_("La autorización no indica la versión de la política."))
        accepted_at = parse_app_datetime(item.get('time'), _("fecha de aceptación"))
        self.env['ff.consent'].create({
            'field_user_id': field_user.id,
            'policy_version': version,
            'accepted_at': accepted_at,
            'uuid': item['uuid'],
        })
        field_user.write({'consent_version': version, 'consent_date': accepted_at})

    @api.model
    def _handle_workday_start(self, field_user, item, data, skew):
        start = parse_app_datetime(item.get('time'), _("hora de inicio"))
        lat, lng, _accuracy = parse_coordinate(data)
        try:
            day = fields.Date.to_date(data.get('date'))
        except (TypeError, ValueError):
            day = False
        if not day:
            raise ValidationError(_("El inicio de jornada no trae la fecha."))
        Workday = self.env['ff.workday']
        if Workday.search_count([('field_user_id', '=', field_user.id), ('date', '=', day),
                                 ('end_time', '=', False)]):
            raise ValidationError(_("Ya hay una jornada abierta para ese día."))
        Workday.create({
            'field_user_id': field_user.id,
            'date': day,
            'start_time': start,
            'start_lat': lat,
            'start_lng': lng,
            'uuid': item['uuid'].lower(),
        })

    @api.model
    def _handle_workday_end(self, field_user, item, data, skew):
        end = parse_app_datetime(item.get('time'), _("hora de fin"))
        lat, lng, _accuracy = parse_coordinate(data)
        workday = self.env['ff.workday'].search([
            ('uuid', '=', str(data.get('workday_uuid') or '').lower()),
            ('field_user_id', '=', field_user.id),
        ], limit=1)
        if not workday:
            raise ValidationError(_("No se encontró la jornada que se quiere cerrar."))
        if workday.end_time and not workday.auto_closed:
            raise ValidationError(_("La jornada ya estaba cerrada."))
        # Si Odoo la había cerrado automáticamente, manda el cierre real de la persona.
        workday.write({'end_time': end, 'end_lat': lat, 'end_lng': lng, 'auto_closed': False})

    @api.model
    def _handle_checkin(self, field_user, item, data, skew):
        visit = self._get_visit(field_user, data, ('planned',), _("La visita ya tiene check-in o fue cancelada."))
        when = parse_app_datetime(item.get('time'), _("hora del check-in"))
        lat, lng, accuracy = parse_coordinate(data)
        distance = visit._distance_to_point(lat, lng)
        radius = visit.partner_id.ff_radius_m or get_param(self.env, 'default_radius_m')
        low_accuracy = bool(data.get('low_accuracy')) or (
            accuracy and accuracy > get_param(self.env, 'min_accuracy_m'))
        try:
            distance_app = float(data.get('distance_m') or 0.0)
        except (TypeError, ValueError):
            distance_app = 0.0
        out = distance is not False and distance > radius
        visit.write({
            'state': 'in_progress',
            'checkin_time': when,
            'checkin_lat': lat,
            'checkin_lng': lng,
            'checkin_accuracy': accuracy,
            'checkin_distance_m': distance or 0.0,
            'checkin_distance_app_m': distance_app,
            'checkin_low_accuracy': low_accuracy,
            'out_of_geofence': out,
            'received_at': fields.Datetime.now(),
            'review_state': 'pending' if out else visit.review_state,
        })
        if data.get('mock'):
            visit._flag_suspicious(_("Ubicación simulada detectada por el teléfono"))
        self._check_clock(visit, skew)
        return visit

    @api.model
    def _handle_checkout(self, field_user, item, data, skew):
        visit = self._get_visit(field_user, data, ('in_progress',), _("La visita no tiene un check-in abierto."))
        when = parse_app_datetime(item.get('time'), _("hora del check-out"))
        lat, lng, accuracy = parse_coordinate(data)
        distance = visit._distance_to_point(lat, lng)
        duration = int((when - visit.checkin_time).total_seconds() // 60) if visit.checkin_time else 0
        visit.write({
            'state': 'done',
            'checkout_time': when,
            'checkout_lat': lat,
            'checkout_lng': lng,
            'checkout_accuracy': accuracy,
            'checkout_distance_m': distance or 0.0,
            'duration_min': max(0, duration),
        })
        if duration < 0:
            visit._flag_suspicious(_("Hora de salida anterior a la de llegada"))
        self._check_clock(visit, skew)
        return visit

    @api.model
    def _handle_not_done(self, field_user, item, data, skew):
        visit = self._get_visit(field_user, data, ('planned',), _("La visita ya fue registrada o cancelada."))
        when = parse_app_datetime(item.get('time'), _("hora del reporte"))
        reason = self.env['ff.reason'].browse(int(data.get('reason_id') or 0)).exists()
        if not reason or reason.kind != 'not_done':
            raise ValidationError(_("Indique un motivo válido para la visita no realizada."))
        vals = {
            'state': 'not_done',
            'not_done_reason_id': reason.id,
            'not_done_note': (data.get('note') or '')[:500] or False,
            'not_done_time': when,
            'received_at': fields.Datetime.now(),
        }
        if data.get('lat') is not None and data.get('lng') is not None:
            lat, lng, _accuracy = parse_coordinate(data)
            vals.update({'not_done_lat': lat, 'not_done_lng': lng})
        visit.write(vals)
        self._check_clock(visit, skew)
        return visit

    @api.model
    def _handle_answers(self, field_user, item, data, skew):
        visit = self._get_visit(field_user, data, ('in_progress', 'done'),
                                _("La visita no tiene check-in: no se pueden guardar respuestas."))
        answers = data.get('answers')
        if not isinstance(answers, list):
            raise ValidationError(_("El checklist no trae respuestas."))
        Question = self.env['ff.checklist.question'].with_context(active_test=False)
        Answer = self.env['ff.visit.answer']
        existing = {answer.question_id.id: answer for answer in visit.answer_ids}
        for answer in answers:
            question = Question.browse(int((answer or {}).get('question_id') or 0)).exists()
            if not question:
                continue  # la pregunta se eliminó después de que la app la descargó
            raw = answer.get('value')
            value, number = self._format_answer(question, raw)
            vals = {'value': value, 'value_number': number}
            if question.id in existing:
                existing[question.id].write(vals)
            else:
                existing[question.id] = Answer.create(dict(vals, visit_id=visit.id, question_id=question.id))
        return visit

    @api.model
    def _format_answer(self, question, raw):
        if question.answer_type == 'yesno':
            if raw in (True, 'true', 'si', 'sí', 'yes', 1, '1'):
                return _("Sí"), 1.0
            if raw in (False, 'false', 'no', 0, '0'):
                return _("No"), 0.0
            return False, 0.0
        if question.answer_type == 'number':
            try:
                number = float(raw)
            except (TypeError, ValueError):
                return False, 0.0
            return ('%g' % number), number
        return (str(raw).strip()[:500] if raw not in (None, False) else False), 0.0

    @api.model
    def _handle_stockouts(self, field_user, item, data, skew):
        visit = self._get_visit(field_user, data, ('in_progress', 'done'),
                                _("La visita no tiene check-in: no se pueden guardar agotados."))
        lines = data.get('lines')
        if not isinstance(lines, list):
            raise ValidationError(_("El reporte de agotados no trae productos."))
        Product = self.env['product.product'].with_context(active_test=False)
        kinds = dict(self.env['ff.stockout']._fields['kind'].selection)
        vals_list = []
        for line in lines:
            product = Product.browse(int((line or {}).get('product_id') or 0)).exists()
            if not product:
                raise ValidationError(_("Uno de los productos reportados ya no existe en Odoo."))
            kind = line.get('kind')
            if kind not in kinds:
                raise ValidationError(_("Tipo de agotado desconocido: %s", kind))
            try:
                qty = float(line.get('qty') or 0.0)
            except (TypeError, ValueError):
                qty = 0.0
            if kind in ('total', 'low') and (qty <= 0 or qty != int(qty)):
                raise ValidationError(_(
                    "La cantidad a pedir de %s debe ser un entero mayor que 0.", product.display_name))
            vals_list.append({
                'visit_id': visit.id,
                'product_id': product.id,
                'kind': kind,
                'qty_to_order': max(qty, 0.0),
                'note': (line.get('note') or '')[:250] or False,
            })
        # El reporte reemplaza lo que la visita tuviera sin orden de surtido.
        visit.stockout_ids.filtered(lambda s: not s.replenishment_id).unlink()
        self.env['ff.stockout'].create(vals_list)
        return visit

    # ------------------------------------------------------------------
    # FOTOS
    # ------------------------------------------------------------------
    @api.model
    def _store_photo(self, field_user, uuid, visit_id, stage, image_b64, meta):
        """Guarda una foto. Devuelve 'accepted' o 'duplicate'; lanza ValidationError si no aplica."""
        uuid = str(uuid or '').lower()
        if not UUID_RE.match(uuid):
            raise ValidationError(_("La foto no trae un identificador válido."))
        Photo = self.env['ff.visit.photo']
        if Photo.search_count([('uuid', '=', uuid)]):
            return 'duplicate'
        visit = self.env['ff.visit'].browse(int(visit_id or 0)).exists()
        if not visit:
            raise ValidationError(_("La visita de la foto ya no existe en Odoo."))
        if visit.field_user_id != field_user:
            raise ValidationError(_("La visita fue reasignada a otra persona."))
        if stage not in dict(Photo._fields['stage'].selection):
            stage = 'other'
        vals = {
            'visit_id': visit.id,
            'stage': stage,
            'image': image_b64,
            'uuid': uuid,
            'origin_field_user_id': field_user.id,
            'from_gallery': bool(meta.get('from_gallery')),
            'taken_at': self._safe_datetime(meta.get('taken_at')),
        }
        try:
            vals['lat'] = float(meta.get('lat'))
            vals['lng'] = float(meta.get('lng'))
        except (TypeError, ValueError):
            pass
        Photo.create(vals)
        return 'accepted'

    # ------------------------------------------------------------------
    # PULL
    # ------------------------------------------------------------------
    @api.model
    def _build_snapshot(self, field_user):
        """Todo lo que la app necesita para trabajar la jornada sin red."""
        today = fields.Date.today()
        date_from = today - timedelta(days=1)   # margen por la diferencia horaria con UTC
        date_to = today + timedelta(days=get_param(self.env, 'route_days_ahead'))
        visits = self.env['ff.visit'].search([
            ('field_user_id', '=', field_user.id),
            '|',
            '&', '&', ('planned_date', '>=', date_from), ('planned_date', '<=', date_to),
            ('state', '!=', 'cancelled'),
            ('state', '=', 'in_progress'),
        ], order='planned_date, sequence, id')

        Template = self.env['ff.checklist.template']
        partners = visits.partner_id
        templates = Template.browse()
        pdvs = []
        all_products = False
        product_ids = set()
        for partner in partners:
            before = Template._for_partner(partner, 'before')
            after = Template._for_partner(partner, 'after')
            templates |= before | after
            portfolio = partner._ff_portfolio()
            if portfolio:
                product_ids.update(portfolio.ids)
            else:
                all_products = True
            pdvs.append({
                'id': partner.id,
                'name': partner.name or partner.display_name,
                'customer': partner.commercial_partner_id.name or '',
                'address': ', '.join(filter(None, [partner.street, partner.street2, partner.city])),
                'lat': partner.partner_latitude,
                'lng': partner.partner_longitude,
                'has_location': partner.ff_has_location,
                'radius_m': partner.ff_radius_m or get_param(self.env, 'default_radius_m'),
                'own_point': partner.ff_own_point,
                'checklist_before_id': before.id or False,
                'checklist_after_id': after.id or False,
                'portfolio': sorted(portfolio.ids) if portfolio else False,
            })

        Product = self.env['product.product'].with_company(field_user.company_id)
        if all_products:
            products = Product.search([('sale_ok', '=', True)], order='default_code, id', limit=MAX_PRODUCTS)
            products |= Product.browse(list(product_ids))
        else:
            products = Product.browse(sorted(product_ids)).filtered('active')

        workday = self.env['ff.workday'].search([
            ('field_user_id', '=', field_user.id), ('end_time', '=', False),
        ], order='date desc, id desc', limit=1)
        policy_version = str(get_param(self.env, 'policy_version'))
        policy_text = self.env['ir.config_parameter'].sudo().get_param(
            'odone_field_force.policy_text') or DEFAULT_POLICY_TEXT

        snapshot = {
            'profile': {
                'id': field_user.id,
                'name': field_user.name,
                'document': field_user.document,
                'role': field_user.role,
                'role_label': dict(field_user._fields['role'].selection).get(field_user.role),
                'supervisor': field_user.supervisor_id.name or False,
                'company': field_user.company_id.name,
            },
            'config': {
                'min_accuracy_m': get_param(self.env, 'min_accuracy_m'),
                'gps_timeout_s': get_param(self.env, 'gps_timeout_s'),
                'session_days': get_param(self.env, 'session_days'),
                'policy_version': policy_version,
                'policy_text': policy_text,
                'consent_ok': field_user.consent_version == policy_version,
                # versión de la app Android publicada, para que la app avise si hay una más nueva
                'android': self.env['ff.app.release']._release_info(),
            },
            'visits': [{
                'id': visit.id,
                'partner_id': visit.partner_id.id,
                'planned_date': fields.Date.to_string(visit.planned_date),
                'sequence': visit.sequence,
                'state': visit.state,
                'checkin_time': self._iso(visit.checkin_time),
                'checkout_time': self._iso(visit.checkout_time),
                'out_of_geofence': visit.out_of_geofence,
                'duration_min': visit.duration_min,
            } for visit in visits],
            'pdvs': pdvs,
            'products': [{
                'id': product.id,
                'name': product.name,
                'code': product.default_code or '',
                'barcode': product.barcode or '',
                'uom': product.uom_id.name or '',
            } for product in products],
            'checklists': [{
                'id': template.id,
                'name': template.name,
                'stage': template.stage,
                'min_photos': template.min_photos,
                'questions': [{
                    'id': question.id,
                    'name': question.name,
                    'type': question.answer_type,
                    'options': question._option_list(),
                    'required': question.required,
                } for question in template.question_ids],
            } for template in templates],
            'reasons': [{
                'id': reason.id, 'name': reason.name, 'kind': reason.kind,
            } for reason in self.env['ff.reason'].search([])],
            'workday': {
                'uuid': workday.uuid,
                'date': fields.Date.to_string(workday.date),
                'start_time': self._iso(workday.start_time),
            } if workday else False,
        }
        digest = hashlib.sha1(
            json.dumps(snapshot, sort_keys=True, default=str).encode()).hexdigest()
        return snapshot, digest

    @api.model
    def _iso(self, value):
        return value.strftime('%Y-%m-%dT%H:%M:%SZ') if value else False

    @api.autovacuum
    def _gc_sync_records(self):
        """El registro de sincronización es para diagnóstico: se conserva 90 días."""
        limit = fields.Datetime.now() - timedelta(days=90)
        self.sudo().search([('received_at', '<', limit)]).unlink()
