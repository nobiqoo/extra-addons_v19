# -*- coding: utf-8 -*-
import base64
import json
import uuid

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged

from .common import create_employee

API = '/api/sst/v1'
PNG = base64.b64encode(b'\x89PNG\r\n\x1a\n' + b'0' * 20).decode()


@tagged('post_install', '-at_install')
class TestMobileApi(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.user = new_test_user(cls.env, login='sst_movil', password='sst_movil_pwd_123',
                                 groups='hseq_colombia.group_safety_user')
        cls.employee = create_employee(cls.env, {'name': 'Trabajador App'})
        cls.location = cls.env['safety.location'].create({'name': 'Sede App'})

    def _post(self, path, payload, token=None, device=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer %s' % token
        if device:
            headers['X-Device-Id'] = str(device)
        return self.url_open(API + path, data=json.dumps(payload), headers=headers)

    def _login(self):
        res = self._post('/login', {'login': 'sst_movil', 'password': 'sst_movil_pwd_123',
                                    'device_name': 'Pixel', 'platform': 'android'})
        self.assertEqual(res.status_code, 200, res.text)
        return res.json()

    def test_login_pull_push(self):
        bad = self._post('/login', {'login': 'sst_movil', 'password': 'mala'})
        self.assertEqual(bad.status_code, 401)
        auth = self._login()
        token, device = auth['token'], auth['device_id']
        self.assertEqual(auth['user']['login'], 'sst_movil')

        pull = self.url_open(API + '/sync/pull', headers={'Authorization': 'Bearer %s' % token,
                                                         'X-Device-Id': str(device)})
        self.assertEqual(pull.status_code, 200, pull.text)
        data = pull.json()
        self.assertTrue(any(e['id'] == self.employee.id for e in data['employees']))
        self.assertTrue(any(c['type'] == 'injury' for c in data['furat']))
        injury = next(c['id'] for c in data['furat'] if c['type'] == 'injury')

        op_uuid = str(uuid.uuid4())
        ops = {'operations': [
            {'uuid': op_uuid, 'type': 'incident', 'created_at': '2026-11-16T10:00:00-05:00', 'data': {
                'name': 'Resbalón en bodega', 'incident_type': 'first_aid', 'location_id': self.location.id,
                'date': '2026-11-16T09:30:00-05:00', 'description': 'Piso mojado',
                'injured_ids': [self.employee.id], 'injury_type_ids': [injury], 'latitude': 4.65,
                'longitude': -74.05, 'photos': [{'data': PNG, 'name': 'piso.png', 'mimetype': 'image/png'}]}},
            {'uuid': str(uuid.uuid4()), 'type': 'nope', 'data': {}},
        ]}
        res = self._post('/sync/push', ops, token, device).json()['results']
        self.assertEqual(res[0]['status'], 'done', res)
        self.assertEqual(res[1]['status'], 'error')
        incident = self.env['safety.incident'].browse(res[0]['res_id'])
        self.assertEqual(incident.create_uid, self.user)
        self.assertEqual(incident.hse_injury_type_ids.id, injury)
        self.assertEqual(fields.Datetime.to_string(incident.date), '2026-11-16 14:30:00')
        self.assertEqual(self.env['ir.attachment'].search_count([('res_model', '=', 'safety.incident'),
                                                                 ('res_id', '=', incident.id)]), 1)
        # Reenvío del mismo lote: no duplica
        again = self._post('/sync/push', ops, token, device).json()['results']
        self.assertTrue(again[0].get('duplicate'))
        self.assertEqual(self.env['safety.incident'].search_count([('name', '=', 'Resbalón en bodega')]), 1)

        # Equipo de emergencia por código QR y control de ingreso de contratista desconocido
        self.env['hse.emergency.equipment'].create({'code': 'EXT-APP', 'equipment_type': 'extinguisher'})
        res = self._post('/sync/push', {'operations': [
            {'uuid': str(uuid.uuid4()), 'type': 'equipment_check',
             'data': {'equipment_id': 0, 'code': 'EXT-APP', 'pressure_ok': False}},
            {'uuid': str(uuid.uuid4()), 'type': 'contractor_access', 'data': {'identification': '999'}},
        ]}, token, device).json()['results']
        self.assertEqual(res[0]['status'], 'done', res)
        self.assertEqual(res[1]['status'], 'error')

        # Cerrar sesión revoca la clave
        self._post('/logout', {}, token, device)
        denied = self.url_open(API + '/sync/pull', headers={'Authorization': 'Bearer %s' % token})
        self.assertEqual(denied.status_code, 401)

    def test_token_only_for_sst_api(self):
        """La clave de la app no abre XML-RPC ni sirve como contraseña para renovarse."""
        import xmlrpc.client
        token = self._login()['token']
        models = self.xmlrpc_object  # lleva la cookie de prueba que exige Odoo 19
        with self.assertRaises(xmlrpc.client.Fault):
            models.execute_kw(self.env.cr.dbname, self.user.id, token, 'res.partner', 'search_read', [[]],
                              {'fields': ['name'], 'limit': 1})
        relogin = self._post('/login', {'login': 'sst_movil', 'password': token})
        self.assertEqual(relogin.status_code, 401)
        key = self.env['res.users.apikeys'].search([('user_id', '=', self.user.id)])
        self.assertEqual(set(key.mapped('scope')), {'hseq_colombia.sst_mobile'})

    def test_user_without_sst_access(self):
        new_test_user(self.env, login='sin_sst', password='sin_sst_pwd_123', groups='base.group_user')
        res = self._post('/login', {'login': 'sin_sst', 'password': 'sin_sst_pwd_123'})
        self.assertEqual(res.status_code, 403)


@tagged('post_install', '-at_install')
class TestSharedDevice(HttpCase):
    """Dispositivo compartido: trabajadores sin usuario de Odoo que se identifican con PIN."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.responsible = new_test_user(cls.env, login='sst_tablet', password='sst_tablet_pwd_123',
                                        groups='hseq_colombia.group_safety_user')
        cls.worker = create_employee(cls.env, {'name': 'Operario Compartido', 'sst_pin': '2468',
                                                    'sst_app_enabled': True})
        cls.no_app = create_employee(cls.env, {'name': 'Sin app', 'sst_pin': '1111'})
        cls.location = cls.env['safety.location'].create({'name': 'Frente 3'})
        cls.device = cls.env['hse.mobile.device'].create({'name': 'Tablet frente 3', 'mode': 'shared',
                                                          'user_id': cls.responsible.id})

    def _post(self, path, payload, token=None, device=None):
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = 'Bearer %s' % token
        if device:
            headers['X-Device-Id'] = str(device)
        return self.url_open(API + path, data=json.dumps(payload), headers=headers)

    def test_shared_flow(self):
        self.device.action_generate_code()
        code = self.device.activation_code
        self.assertEqual(len(code), 8)
        self.assertEqual(self._post('/activate', {'code': 'XXXXXXXX'}).status_code, 403)
        res = self._post('/activate', {'code': code, 'platform': 'android'})
        self.assertEqual(res.status_code, 200, res.text)
        auth = res.json()
        self.assertTrue(auth['shared'])
        token, device = auth['token'], auth['device_id']
        self.assertEqual(self._post('/activate', {'code': code}).status_code, 403, 'el código es de un solo uso')

        pull = self.url_open(API + '/sync/pull', headers={'Authorization': 'Bearer %s' % token,
                                                         'X-Device-Id': str(device)}).json()
        self.assertTrue(pull['shared'])
        names = [w['name'] for w in pull['field_workers']]
        self.assertIn('Operario Compartido', names)
        self.assertNotIn('Sin app', names)
        w = next(w for w in pull['field_workers'] if w['name'] == 'Operario Compartido')
        self.assertNotIn('"2468"', json.dumps(w))  # el PIN nunca viaja en claro
        import hashlib
        self.assertEqual(w['pin_hash'], hashlib.sha256((w['salt'] + '2468').encode()).hexdigest())

        ok_uuid = str(uuid.uuid4())
        ops = {'operations': [
            {'uuid': ok_uuid, 'type': 'incident', 'data': {
                'name': 'Cable expuesto', 'incident_type': 'near_miss', 'location_id': self.location.id,
                'description': 'Cable sin canaleta', '_field_worker_id': self.worker.id}},
            {'uuid': str(uuid.uuid4()), 'type': 'incident', 'data': {'name': 'Sin trabajador'}},
            {'uuid': str(uuid.uuid4()), 'type': 'incident', 'data': {'name': 'No habilitado',
                                                                      '_field_worker_id': self.no_app.id}},
            {'uuid': str(uuid.uuid4()), 'type': 'alcohol_test', 'data': {'_field_worker_id': self.worker.id}},
        ]}
        res = self._post('/sync/push', ops, token, device).json()['results']
        self.assertEqual([r['status'] for r in res], ['done', 'error', 'error', 'error'], res)
        incident = self.env['safety.incident'].browse(res[0]['res_id'])
        self.assertEqual(incident.create_uid, self.responsible)
        self.assertIn('Operario Compartido', incident.message_ids.mapped('body')[0])
        log = self.env['hse.mobile.operation'].search([('uuid', '=', ok_uuid)])
        self.assertEqual(log.field_employee_id, self.worker)
        # Reenvío: no duplica
        again = self._post('/sync/push', {'operations': ops['operations'][:1]}, token, device).json()['results']
        self.assertTrue(again[0].get('duplicate'))
        # Cambiar el PIN cambia la sal; revocar desconecta
        self.worker.sst_pin = '1357'
        self.device.action_revoke()
        denied = self.url_open(API + '/sync/pull', headers={'Authorization': 'Bearer %s' % token})
        self.assertEqual(denied.status_code, 401)

    def test_personal_device_cannot_generate_code(self):
        personal = self.env['hse.mobile.device'].create({'name': 'Mi celular', 'user_id': self.responsible.id})
        with self.assertRaises(Exception):
            personal.action_generate_code()

    def test_activation_code_protected(self):
        """Un usuario SST no ve el código ni puede generar códigos para otro responsable."""
        from odoo.exceptions import AccessError, UserError
        self.device.action_generate_code()
        other = new_test_user(self.env, login='sst_curioso', groups='hseq_colombia.group_safety_user')
        with self.assertRaises(AccessError):
            self.device.with_user(other).read(['activation_code'])
        with self.assertRaises(AccessError):
            self.device.with_user(other).action_generate_code()
        manager = new_test_user(self.env, login='sst_jefe', groups='hseq_colombia.group_safety_manager')
        with self.assertRaises(UserError):
            self.device.with_user(manager).action_generate_code()
        own = self.env['hse.mobile.device'].create({'name': 'Tablet jefe', 'mode': 'shared', 'user_id': manager.id})
        own.with_user(manager).action_generate_code()
        self.assertTrue(own.activation_code)

    def test_admin_cannot_be_shared_responsible(self):
        from odoo.exceptions import UserError
        device = self.env['hse.mobile.device'].create({'name': 'Tablet admin', 'mode': 'shared',
                                                       'user_id': self.env.ref('base.user_admin').id})
        with self.assertRaises(UserError):
            device.action_generate_code()
        # Código generado antes de la corrección: /activate tampoco lo acepta
        device.sudo().write({'activation_code': 'ADMIN234', 'activation_expiry': fields.Datetime.add(
            fields.Datetime.now(), hours=1)})
        self.assertEqual(self._post('/activate', {'code': 'ADMIN234'}).status_code, 403)

    def test_pin_is_not_employee_pin(self):
        """La app usa su propio PIN: el PIN de Asistencias/TPV no viaja al dispositivo."""
        self.worker.pin = '9999'
        self.device._field_workers()
        w = next(w for w in self.device._field_workers() if w['id'] == self.worker.id)
        import hashlib
        self.assertNotEqual(w['pin_hash'], hashlib.sha256((w['salt'] + '9999').encode()).hexdigest())
        # Un oficial de RR. HH. (no administrador) puede cambiar el PIN de la app
        hr_user = new_test_user(self.env, login='rrhh', groups='hr.group_hr_user')
        old_salt = self.worker.sudo().sst_pin_salt
        self.worker.with_user(hr_user).sst_pin = '8642'
        self.assertNotEqual(self.worker.sudo().sst_pin_salt, old_salt)
