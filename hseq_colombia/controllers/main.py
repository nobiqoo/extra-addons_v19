# -*- coding: utf-8 -*-
"""API REST de la app móvil SST.

Autenticación: POST /login con usuario y contraseña emite una clave de API
de Odoo para el dispositivo. Las demás rutas usan ``auth='sst_bearer'`` (encabezado
``Authorization: Bearer <clave>``), de modo que todo se ejecuta con el usuario
y sus permisos. Para varias bases de datos, la app envía ``X-Odoo-Database``.
"""
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone

from odoo import _, fields, http
from odoo.exceptions import AccessDenied, AccessError, UserError, ValidationError
from odoo.http import request

from odoo.addons.hseq_colombia.models.base.permit_to_work import WORK_TYPES
from odoo.addons.hseq_colombia.models.mobile.ir_http import SST_API_SCOPE
from odoo.addons.hseq_colombia.models.mobile.mobile import SHARED_BLOCKED_OPS, _check_shared_responsible

_logger = logging.getLogger(__name__)

API = '/api/sst/v1'
API_VERSION = 1
KEY_DAYS = 90
MAX_OPS = 200


def _sel(model, field):
    return [{'value': k, 'label': v} for k, v in request.env[model]._fields[field]._description_selection(request.env)]


def _dt(value):
    """Fecha y hora ISO del dispositivo (con zona) a UTC naive de Odoo."""
    if not value:
        return False
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


class SstMobileApi(http.Controller):

    # ------------------------------------------------------------ utilidades
    def _json(self, data, status=200):
        return request.make_json_response(data, status=status)

    def _body(self):
        raw = request.httprequest.get_data(cache=False) or b'{}'
        try:
            return json.loads(raw)
        except ValueError:
            return {}

    def _device(self):
        device_id = request.httprequest.headers.get('X-Device-Id')
        Device = request.env['hse.mobile.device'].sudo()
        device = Device.browse(int(device_id)).exists() if device_id and device_id.isdigit() else Device
        if device and device.user_id.id != request.env.uid:
            return Device
        return device

    # ------------------------------------------------------------ sesión
    @http.route(f'{API}/ping', type='http', auth='none', methods=['GET'], csrf=False, cors='*')
    def ping(self):
        return self._json({'ok': True, 'api': API_VERSION, 'db': request.db or False,
                           'server_time': fields.Datetime.to_string(fields.Datetime.now())})

    @http.route(f'{API}/login', type='http', auth='none', methods=['POST'], csrf=False, cors='*', readonly=False)
    def login(self):
        if not request.db:
            return self._json({'error': _('Indique la base de datos (encabezado X-Odoo-Database).')}, 400)
        body = self._body()
        credential = {'type': 'password', 'login': body.get('login'), 'password': body.get('password')}
        try:
            auth = request.env['res.users'].authenticate(credential, {'interactive': False})
        except AccessDenied:
            return self._json({'error': _('Usuario o contraseña incorrectos.')}, 401)
        uid = auth['uid']
        user = request.env['res.users'].sudo().browse(uid)
        if not user.has_group('hseq_colombia.group_safety_user'):
            return self._json({'error': _('El usuario no tiene acceso a SST.')}, 403)
        device_name = (body.get('device_name') or 'Dispositivo')[:60]
        key_name = 'App SST · %s · %s' % (device_name, uuid.uuid4().hex[:6])
        expires = fields.Datetime.now() + timedelta(days=KEY_DAYS)
        Key = request.env['res.users.apikeys'].with_user(uid).sudo()
        token = Key._generate(SST_API_SCOPE, key_name, expires)
        apikey = Key.search([('user_id', '=', uid), ('name', '=', key_name)], limit=1)
        platform = body.get('platform') if body.get('platform') in ('android', 'ios') else 'other'
        device = request.env['hse.mobile.device'].sudo().create({
            'name': device_name, 'platform': platform, 'app_version': body.get('app_version'),
            'user_id': uid, 'apikey_id': apikey.id, 'expires_at': expires})
        env = request.env(user=uid)
        return self._json({'token': token, 'device_id': device.id,
                           'expires_at': fields.Datetime.to_string(expires), 'user': self._user_info(env)})

    @http.route(f'{API}/activate', type='http', auth='none', methods=['POST'], csrf=False, cors='*', readonly=False)
    def activate(self):
        """Activa un dispositivo compartido con el código generado en Odoo (un solo uso, 24 horas)."""
        if not request.db:
            return self._json({'error': _('Indique la base de datos (encabezado X-Odoo-Database).')}, 400)
        body = self._body()
        code = (body.get('code') or '').strip().upper()
        Device = request.env['hse.mobile.device'].sudo().with_context(active_test=False)
        device = Device.search([('activation_code', '=', code), ('mode', '=', 'shared')], limit=1) if code else Device
        if not device or not device.activation_expiry or device.activation_expiry < fields.Datetime.now():
            return self._json({'error': _('Código de activación inválido o vencido.')}, 403)
        try:
            _check_shared_responsible(device.user_id)
        except UserError as e:
            return self._json({'error': str(e.args[0])}, 403)
        uid = device.user_id.id
        key_name = 'App SST compartida · %s · %s' % (device.name[:40], uuid.uuid4().hex[:6])
        expires = fields.Datetime.now() + timedelta(days=KEY_DAYS)
        Key = request.env['res.users.apikeys'].with_user(uid).sudo()
        token = Key._generate(SST_API_SCOPE, key_name, expires)
        apikey = Key.search([('user_id', '=', uid), ('name', '=', key_name)], limit=1)
        platform = body.get('platform') if body.get('platform') in ('android', 'ios') else 'other'
        device.write({'apikey_id': apikey.id, 'expires_at': expires, 'activation_code': False,
                      'activation_expiry': False, 'platform': platform, 'active': True,
                      'app_version': body.get('app_version')})
        env = request.env(user=uid)
        info = dict(self._user_info(env), shared=True, device_name=device.name)
        return self._json({'token': token, 'device_id': device.id, 'shared': True,
                           'expires_at': fields.Datetime.to_string(expires), 'user': info})

    @http.route(f'{API}/logout', type='http', auth='sst_bearer', methods=['POST'], csrf=False, cors='*')
    def logout(self):
        device = self._device()
        if device:
            device.action_revoke()
        return self._json({'ok': True})

    def _user_info(self, env):
        user = env.user
        employee = env['hr.employee'].sudo().search([('user_id', '=', user.id)], limit=1)
        return {
            'id': user.id, 'name': user.name, 'login': user.login,
            'company_id': user.company_id.id, 'company_name': user.company_id.name,
            'companies': [{'id': c.id, 'name': c.name} for c in user.company_ids],
            'employee_id': employee.id or False,
            'is_manager': user.has_group('hseq_colombia.group_safety_manager'),
        }

    @http.route(f'{API}/me', type='http', auth='sst_bearer', methods=['GET'], csrf=False, cors='*')
    def me(self):
        return self._json(self._user_info(request.env))

    # ------------------------------------------------------------ descarga
    @http.route(f'{API}/sync/pull', type='http', auth='sst_bearer', methods=['GET'], csrf=False, cors='*', readonly=False)
    def pull(self):
        env = request.env
        companies = env.user.company_ids.ids
        data = {'server_time': fields.Datetime.to_string(fields.Datetime.now()), 'api': API_VERSION,
                'user': self._user_info(env)}
        data['selections'] = {
            'incident_type': _sel('safety.incident', 'incident_type'),
            'severity': _sel('safety.incident', 'severity'),
            'at_type': _sel('safety.incident', 'hse_at_type'),
            'workday': _sel('safety.incident', 'hse_workday'),
            'work_type': [{'value': k, 'label': v} for k, v in WORK_TYPES],
            'alcohol_reason': _sel('hse.alcohol.test', 'reason'),
            'ppe_reason': _sel('safety.ppe.assignment', 'reason'),
        }
        employees = env['hr.employee'].sudo().search([('company_id', 'in', companies)])
        data['employees'] = [{'id': e.id, 'name': e.name, 'job': e.job_id.name or '',
                              'department': e.department_id.name or '',
                              'identification': e.identification_id or '',
                              'is_driver': e.hse_is_driver,
                              'license_ok': bool(e.hse_is_driver and e._hse_driver_ok(fields.Date.today()))}
                             for e in employees]
        data['locations'] = [{'id': l.id, 'name': l.complete_name} for l in env['safety.location'].search([])]
        data['work_centers'] = [{'id': w.id, 'name': w.name, 'risk_class': w.risk_class}
                                for w in env['hse.work.center'].search([])]
        data['furat'] = [{'id': c.id, 'type': c.catalog_type, 'code': c.code, 'name': c.name}
                         for c in env['hse.furat.catalog'].search([])]
        data['inspection_templates'] = [{
            'id': t.id, 'name': t.name, 'type': t.inspection_type, 'location_id': t.location_id.id or False,
            'items': [{'name': l.name, 'criteria': l.criteria or '', 'critical': l.critical} for l in t.line_ids],
        } for t in env['safety.inspection.template'].search([])]
        data['my_inspections'] = [{
            'id': i.id, 'name': i.name, 'date': fields.Date.to_string(i.date), 'area': i.area or '',
            'location': i.location_id.complete_name or '', 'template': i.template_id.name or '',
            'items': [{'id': it.id, 'name': it.name, 'criteria': it.criteria or '', 'critical': it.critical,
                       'result': it.result or False, 'observation': it.observation or ''} for it in i.item_ids],
        } for i in env['safety.inspection'].search([('inspector_id', '=', env.uid),
                                                     ('state', 'in', ('draft', 'in_progress'))])]
        data['my_actions'] = [{
            'id': a.id, 'reference': a.reference, 'name': a.name, 'state': a.state, 'priority': a.priority,
            'due_date': fields.Date.to_string(a.due_date) if a.due_date else False, 'origin': a.origin or '',
            'notes': a.notes or '',
        } for a in env['safety.action'].search([('assigned_to', '=', env.uid),
                                                 ('state', 'in', ('draft', 'in_progress'))])]
        data['permits'] = [{
            'id': p.id, 'name': p.name, 'work_type': p.work_type, 'state': p.state,
            'date_start': fields.Datetime.to_string(p.date_start), 'date_end': fields.Datetime.to_string(p.date_end),
            'exact_location': p.exact_location, 'description': p.description,
            'workers': p.worker_ids.mapped('name') + p.hse_contractor_worker_ids.mapped('name'),
            'checklist': [{'id': c.id, 'name': c.name, 'required': c.required, 'checked': c.checked}
                          for c in p.checklist_ids],
        } for p in env['permit.to.work'].search([('state', 'in', ('draft', 'pending', 'approved', 'in_progress'))],
                                                  limit=200)]
        data['vehicles'] = [{
            'id': v.id, 'name': v.name, 'type': v.vehicle_type, 'can_operate': v.can_operate,
            'doc_status': v.doc_status, 'odometer': v.odometer, 'out_of_service': v.out_of_service,
            'driver_ids': v.driver_ids.ids,
            'items': [{'id': i.id, 'name': i.name, 'group': i.group or '', 'critical': i.critical}
                      for i in v._preop_items()],
        } for v in env['hse.vehicle'].search([])]
        data['equipment'] = [{
            'id': q.id, 'code': q.code, 'name': q.name, 'type': q.equipment_type, 'status': q.status,
            'location': q.exact_location or q.location_id.complete_name or '',
            'next_check_date': fields.Date.to_string(q.next_check_date) if q.next_check_date else False,
            'next_recharge_date': fields.Date.to_string(q.next_recharge_date) if q.next_recharge_date else False,
        } for q in env['hse.emergency.equipment'].search([])]
        data['chemicals'] = [{
            'id': c.id, 'name': c.name, 'signal_word': c.signal_word or False,
            'pictograms': c.pictogram_ids.mapped('code'), 'hazard_statements': c.hazard_statements or '',
            'precautionary_statements': c.precautionary_statements or '', 'first_aid': c.first_aid or '',
            'spill_response': c.spill_response or '', 'ppe': c.ppe_ids.mapped('name'), 'has_sds': bool(c.sds),
            'sds_status': c.sds_status,
            'locations': [{'location': s.location_id.complete_name, 'quantity': s.quantity, 'uom': s.uom or ''}
                          for s in c.stock_ids],
        } for c in env['hse.chemical.product'].search([])]
        data['contractor_workers'] = [{
            'id': w.id, 'name': w.name, 'identification': w.identification, 'contractor': w.partner_id.name,
            'state': w.state, 'issues': (w.issues or '').split('\n') if w.issues else [],
            'valid_until': fields.Date.to_string(w.valid_until) if w.valid_until else False,
            'risk_class': w.risk_class or False, 'work_center_ids': w.work_center_ids.ids,
        } for w in env['hse.contractor.worker'].search([])]
        data['ppe'] = [{'id': p.id, 'name': p.name, 'quantity': p.quantity} for p in env['safety.ppe'].search([])]
        data['trainings'] = [{
            'id': t.id, 'name': t.name, 'date_start': fields.Datetime.to_string(t.date_start), 'state': t.state,
            'attendees': [{'id': a.id, 'employee_id': a.employee_id.id, 'employee': a.employee_id.name,
                           'attended': a.attended} for a in t.attendance_ids],
        } for t in env['safety.training'].search([('state', 'in', ('draft', 'scheduled'))])]
        data['policies'] = [{
            'id': p.id, 'name': p.name, 'type': p.policy_type, 'version': p.version, 'content': p.content or '',
            'pending': p.acknowledgement_ids.filtered(lambda a: a.state == 'pending').mapped(
                lambda a: {'ack_id': a.id, 'employee_id': a.employee_id.id, 'employee': a.employee_id.name}),
        } for p in env['hse.policy'].search([('state', '=', 'published')])]
        Action = env['safety.action']
        data['kpis'] = {
            'open_actions': Action.search_count([('assigned_to', '=', env.uid), ('state', 'in', ('draft', 'in_progress'))]),
            'overdue_actions': Action.search_count([('assigned_to', '=', env.uid), ('is_overdue', '=', True)]),
            'open_incidents': env['safety.incident'].search_count([('state', 'not in', ('closed', 'cancelled'))]),
            'blocked_contractor_workers': sum(1 for w in data['contractor_workers'] if w['state'] == 'blocked'),
            'equipment_due': sum(1 for q in data['equipment'] if q['status'] in ('due', 'overdue')),
            'vehicles_blocked': sum(1 for v in data['vehicles'] if not v['can_operate']),
        }
        device = self._device()
        if device:
            device.last_seen = fields.Datetime.now()
        if device and device.mode == 'shared':
            data['shared'] = True
            data['field_workers'] = device._field_workers()
            data['blocked_ops'] = list(SHARED_BLOCKED_OPS)
        return self._json(data)

    @http.route(f'{API}/chemical/<int:product_id>/sds', type='http', auth='sst_bearer', methods=['GET'], csrf=False,
                cors='*', readonly=True)
    def chemical_sds(self, product_id):
        product = request.env['hse.chemical.product'].browse(product_id).exists()
        if not product or not product.sds:
            return self._json({'error': _('Sin ficha de datos de seguridad.')}, 404)
        stream = request.env['ir.binary']._get_stream_from(product, 'sds', filename=product.sds_name or 'FDS.pdf')
        return stream.get_response(as_attachment=False)

    # ------------------------------------------------------------ envío
    @http.route(f'{API}/sync/push', type='http', auth='sst_bearer', methods=['POST'], csrf=False, cors='*')
    def push(self):
        body = self._body()
        operations = body.get('operations') or []
        if len(operations) > MAX_OPS:
            return self._json({'error': _('Máximo %s operaciones por envío.', MAX_OPS)}, 413)
        env = request.env
        Log = env['hse.mobile.operation'].sudo()
        device = self._device()
        results = []
        for op in operations:
            op_uuid, op_type = op.get('uuid'), op.get('type')
            if not op_uuid or not op_type:
                results.append({'uuid': op_uuid, 'status': 'error', 'error': 'uuid y type son obligatorios'})
                continue
            done = Log.search([('uuid', '=', op_uuid), ('user_id', '=', env.uid)], limit=1)
            if done and done.state == 'done':
                results.append({'uuid': op_uuid, 'status': 'done', 'res_model': done.res_model,
                                'res_id': done.res_id, 'duplicate': True})
                continue
            handler = getattr(self, '_op_%s' % op_type, None)
            log_vals = {'uuid': op_uuid, 'user_id': env.uid, 'device_id': device.id or False, 'op_type': op_type,
                        'client_date': _dt(op.get('created_at'))}
            op_data = dict(op.get('data') or {})
            worker_id = op_data.pop('_field_worker_id', None)
            worker = env['hr.employee']
            shared_error = None
            if device and device.mode == 'shared':
                worker = env['hr.employee'].sudo().browse(int(worker_id or 0)).exists()
                if op_type in SHARED_BLOCKED_OPS:
                    shared_error = _('Esta operación no está permitida en un dispositivo compartido.')
                elif not worker or not worker.sst_app_enabled \
                        or worker.company_id.id not in env.user.company_ids.ids:
                    shared_error = _('Identifique al trabajador con su PIN antes de registrar.')
                log_vals['field_employee_id'] = worker.id or False
            if shared_error:
                result = {'uuid': op_uuid, 'status': 'error', 'error': shared_error}
            elif not handler:
                result = {'uuid': op_uuid, 'status': 'error', 'error': _('Operación desconocida: %s', op_type)}
            else:
                try:
                    with env.cr.savepoint():
                        record = handler(env, op_data)
                        self._attach(env, record, op_data.get('photos'))
                        if worker and hasattr(record, 'message_post'):
                            record.message_post(body=_('Registrado en campo por %(worker)s desde el dispositivo '
                                                       'compartido %(device)s.', worker=worker.name,
                                                       device=device.name))
                    result = {'uuid': op_uuid, 'status': 'done', 'res_model': record._name, 'res_id': record.id,
                              'display_name': record.display_name}
                except (UserError, ValidationError, AccessError) as e:
                    result = {'uuid': op_uuid, 'status': 'error', 'error': str(e.args[0] if e.args else e)}
                except Exception as e:  # noqa: BLE001 - se informa al teléfono sin perder el resto del lote
                    _logger.exception('Error procesando la operación móvil %s', op_uuid)
                    result = {'uuid': op_uuid, 'status': 'error', 'error': str(e)}
            log_vals.update(state=result['status'], error=result.get('error'), res_model=result.get('res_model'),
                            res_id=result.get('res_id'))
            if done:
                done.write(log_vals)
            else:
                Log.create(log_vals)
            results.append(result)
        if device:
            device.write({'last_seen': fields.Datetime.now(),
                          'operation_count': device.operation_count + len(operations)})
        return self._json({'results': results, 'server_time': fields.Datetime.to_string(fields.Datetime.now())})

    def _attach(self, env, record, photos):
        for i, photo in enumerate(photos or []):
            env['ir.attachment'].create({
                'name': photo.get('name') or 'foto_%s.jpg' % (i + 1), 'datas': photo['data'],
                'mimetype': photo.get('mimetype') or 'image/jpeg', 'res_model': record._name, 'res_id': record.id})

    # ------------------------------------------------------------ operaciones
    def _employees(self, env, ids):
        """Valida que los trabajadores sean de las compañías del usuario.

        Los usuarios de SST pueden no tener acceso de lectura a la ficha completa del empleado
        (grupo de RR. HH.); las relaciones con trabajadores se escriben con sudo tras esta validación.
        """
        ids = [i for i in ids or [] if i]
        employees = env['hr.employee'].sudo().browse(ids).exists()
        if len(employees) != len(set(ids)) or employees.filtered(lambda e: e.company_id.id not in env.user.company_ids.ids):
            raise UserError(_('Trabajador no válido para este usuario.'))
        return employees

    def _set_employees(self, env, record, values):
        clean = {}
        for field, ids in values.items():
            employees = self._employees(env, ids)
            clean[field] = [(6, 0, employees.ids)]
        if clean:
            record.sudo().write(clean)

    def _op_incident(self, env, d):
        vals = {
            'name': d['name'], 'date': _dt(d.get('date')) or fields.Datetime.now(),
            'incident_type': d.get('incident_type') or 'near_miss', 'severity': d.get('severity') or 'minor',
            'description': d.get('description') and '<p>%s</p>' % d['description'].replace('\n', '<br/>'),
            'location_id': d.get('location_id'), 'location_detail': d.get('location_detail'),
            'injury_involved': bool(d.get('injured_ids')),
            'hse_employee_id': self._employees(env, (d.get('injured_ids') or [])[:1]).id or False,
            'hse_at_type': d.get('at_type'), 'hse_workday': d.get('workday'),
            'hse_injury_type_ids': [(6, 0, d.get('injury_type_ids') or [])],
            'hse_body_part_ids': [(6, 0, d.get('body_part_ids') or [])],
            'hse_agent_id': d.get('agent_id'), 'hse_mechanism_id': d.get('mechanism_id'),
            'hse_site_id': d.get('site_id'), 'hse_latitude': d.get('latitude'), 'hse_longitude': d.get('longitude'),
            'hse_mobile_uuid': d.get('uuid'),
        }
        incident = env['safety.incident'].create({k: v for k, v in vals.items() if v is not None})
        self._set_employees(env, incident, {'injured_employee_ids': d.get('injured_ids'),
                                            'witness_ids': d.get('witness_ids')})
        return incident

    def _inspection_items(self, inspection, items):
        by_id = {i.id: i for i in inspection.item_ids}
        for item in items:
            rec = by_id.get(item.get('id'))
            vals = {'result': item.get('result') or False, 'observation': item.get('observation') or False}
            if item.get('photo'):
                vals['photo'] = item['photo']
            if rec:
                rec.write(vals)
            else:
                vals.update(name=item['name'], critical=item.get('critical', False), criteria=item.get('criteria'))
                inspection.write({'item_ids': [(0, 0, vals)]})

    def _op_inspection(self, env, d):
        Inspection = env['safety.inspection']
        if d.get('inspection_id'):
            inspection = Inspection.browse(d['inspection_id']).exists()
            if not inspection:
                raise UserError(_('La inspección ya no existe.'))
        else:
            inspection = Inspection.create({
                'template_id': d.get('template_id'), 'date': d.get('date') or fields.Date.today(),
                'location_id': d.get('location_id'), 'area': d.get('area'), 'inspector_id': env.uid})
        if inspection.state == 'draft':
            inspection.action_start()
        self._inspection_items(inspection, d.get('items') or [])
        if d.get('notes'):
            inspection.notes = '<p>%s</p>' % d['notes']
        if d.get('finish'):
            inspection.action_done()
            if inspection.failed_items and d.get('generate_actions', True):
                inspection.action_generate_actions()
        return inspection

    def _op_action_update(self, env, d):
        action = env['safety.action'].browse(d['action_id']).exists()
        if not action:
            raise UserError(_('La acción ya no existe.'))
        if d.get('note'):
            action.message_post(body=d['note'])
        if action.state == 'draft' and d.get('status') in ('in_progress', 'done'):
            action.action_start()
        if d.get('status') == 'done':
            action.action_done()
        return action

    def _op_permit_create(self, env, d):
        permit = env['permit.to.work'].create({
            'work_type': d['work_type'], 'date_start': _dt(d['date_start']), 'date_end': _dt(d['date_end']),
            'location_id': d.get('location_id'), 'exact_location': d['exact_location'],
            'description': d['description'], 'safety_measures': d.get('safety_measures'),
        })
        self._set_employees(env, permit, {'worker_ids': d.get('worker_ids')})
        if d.get('submit'):
            permit.action_submit()
        return permit

    def _op_permit_check(self, env, d):
        permit = env['permit.to.work'].browse(d['permit_id']).exists()
        if not permit:
            raise UserError(_('El permiso ya no existe.'))
        checks = {c['id']: c for c in d.get('checklist') or []}
        for line in permit.checklist_ids.filtered(lambda l: l.id in checks):
            line.write({'checked': bool(checks[line.id].get('checked')), 'notes': checks[line.id].get('notes')})
        if d.get('submit') and permit.state == 'draft':
            permit.action_submit()
        return permit

    def _op_preoperational(self, env, d):
        return env['hse.vehicle.preoperational'].create({
            'vehicle_id': d['vehicle_id'], 'driver_id': d['driver_id'], 'date': _dt(d.get('date')) or fields.Datetime.now(),
            'odometer': d.get('odometer') or 0, 'signature': d.get('signature'), 'notes': d.get('notes'),
            'latitude': d.get('latitude') or 0, 'longitude': d.get('longitude') or 0,
            'line_ids': [(0, 0, {'item_id': l.get('item_id'), 'name': l['name'], 'critical': l.get('critical', False),
                                 'result': l.get('result') or 'ok', 'observation': l.get('observation'),
                                 'photo': l.get('photo')}) for l in d.get('lines') or []],
        })

    def _op_alcohol_test(self, env, d):
        return env['hse.alcohol.test'].create({
            'employee_id': d['employee_id'], 'date': _dt(d.get('date')) or fields.Datetime.now(),
            'test_type': d.get('test_type') or 'alcohol', 'reason': d.get('reason') or 'random',
            'device': d.get('device'), 'value': d.get('value') or 0, 'result': d['result'],
            'consent': bool(d.get('consent')), 'signature': d.get('signature'), 'actions_taken': d.get('actions_taken'),
        })

    def _op_driving_log(self, env, d):
        return env['hse.driving.log'].create({
            'employee_id': d['employee_id'], 'vehicle_id': d.get('vehicle_id'), 'start': _dt(d['start']),
            'end': _dt(d['end']), 'km': d.get('km') or 0, 'route': d.get('route')})

    def _op_equipment_check(self, env, d):
        equipment = env['hse.emergency.equipment'].browse(d['equipment_id']).exists()
        if not equipment:
            equipment = env['hse.emergency.equipment'].search([('code', '=', d.get('code'))], limit=1)
        if not equipment:
            raise UserError(_('Equipo no encontrado.'))
        vals = {'equipment_id': equipment.id, 'date': d.get('date') or fields.Date.today(), 'notes': d.get('notes'),
                'photo': d.get('photo')}
        for key in ('accessible', 'signage', 'physical_ok', 'pressure_ok', 'seal_ok', 'supplies_ok'):
            vals[key] = bool(d.get(key, True))
        return env['hse.emergency.equipment.check'].create(vals)

    def _op_ppe_delivery(self, env, d):
        assignment = env['safety.ppe.assignment'].create({
            'ppe_id': d['ppe_id'], 'employee_id': d['employee_id'], 'quantity': d.get('quantity') or 1,
            'reason': d.get('reason') or 'new', 'training_given': bool(d.get('training_given')),
            'issue_date': d.get('date') or fields.Date.today(), 'signature': d['signature'], 'notes': d.get('notes'),
        })
        assignment.action_assign()
        return assignment

    def _op_training_attendance(self, env, d):
        Attendance = env['safety.training.attendance']
        training = env['safety.training'].browse(d['training_id']).exists()
        if not training:
            raise UserError(_('La capacitación ya no existe.'))
        line = Attendance.search([('training_id', '=', training.id), ('employee_id', '=', d['employee_id'])], limit=1)
        vals = {'attended': True, 'hse_signature': d.get('signature'),
                'hse_signed_on': _dt(d.get('date')) or fields.Datetime.now()}
        if line:
            line.write(vals)
        else:
            line = Attendance.create(dict(vals, training_id=training.id, employee_id=d['employee_id']))
        return line

    def _op_contractor_access(self, env, d):
        worker = env['hse.contractor.worker'].browse(d.get('worker_id') or 0).exists()
        if not worker and d.get('identification'):
            worker = env['hse.contractor.worker'].search([('identification', '=', d['identification'])], limit=1)
        if not worker:
            raise UserError(_('Trabajador del contratista no registrado.'))
        return env['hse.contractor.access'].create({
            'contractor_worker_id': worker.id, 'work_center_id': d.get('work_center_id'),
            'date_in': _dt(d.get('date')) or fields.Datetime.now(), 'device_result': d.get('device_result'),
            'notes': d.get('notes')})

    def _op_acknowledgement(self, env, d):
        Ack = env['hse.acknowledgement']
        ack = Ack.browse(d.get('ack_id') or 0).exists()
        if not ack:
            ack = Ack.search([('policy_id', '=', d['policy_id']), ('employee_id', '=', d['employee_id'])], limit=1)
        if not ack:
            ack = Ack.create({'policy_id': d['policy_id'], 'employee_id': d['employee_id']})
        ack.action_acknowledge(method='mobile', signature=d.get('signature'))
        return ack
