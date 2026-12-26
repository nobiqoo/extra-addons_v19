# -*- coding: utf-8 -*-
import base64
import io
import plistlib
import struct
import uuid
import zipfile
from datetime import datetime, timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

API = '/ff/api/v1'
# PNG de 1x1 válido
PNG = base64.b64decode(
    'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==')
# Punto de venta de prueba (Bogotá) y un punto a ~1 km
PDV_LAT, PDV_LNG = 4.6533, -74.0836
FAR_LAT, FAR_LNG = 4.6623, -74.0836


def fake_apk(version_name=None, version_code=0, package='co.prueba.app', filler=b''):
    """APK mínimo para las pruebas. Con versión arma un AndroidManifest.xml binario válido;
    sin versión deja un manifiesto ilegible (se acepta, pero la versión se escribe a mano)."""
    if version_name:
        strings = ['versionCode', 'versionName', 'package', 'manifest', version_name, package]
        blobs, offsets = b'', []
        for text in strings:
            offsets.append(len(blobs))
            blobs += struct.pack('<H', len(text)) + text.encode('utf-16-le') + b'\x00\x00'
        blobs += b'\x00' * (-len(blobs) % 4)
        strings_start = 28 + 4 * len(strings)
        pool = struct.pack('<HHIIIIII', 0x0001, 28, strings_start + len(blobs), len(strings), 0, 0, strings_start, 0)
        pool += struct.pack('<%dI' % len(offsets), *offsets) + blobs
        resources = struct.pack('<HHI', 0x0180, 8, 16) + struct.pack('<II', 0x0101021B, 0x0101021C)
        none = 0xFFFFFFFF
        attributes = (
            struct.pack('<IIIHBBI', none, 0, none, 8, 0, 0x10, version_code)
            + struct.pack('<IIIHBBI', none, 1, 4, 8, 0, 0x03, 4)
            + struct.pack('<IIIHBBI', none, 2, 5, 8, 0, 0x03, 5))
        element = struct.pack('<HHI', 0x0102, 16, 16 + 20 + len(attributes)) + struct.pack('<II', 1, none)
        element += struct.pack('<IIHHHHHH', none, 3, 20, 20, 3, 0, 0, 0) + attributes
        body = pool + resources + element
        manifest = struct.pack('<HHI', 0x0003, 8, 8 + len(body)) + body
    else:
        manifest = b'\x03\x00\x08\x00ilegible'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('AndroidManifest.xml', manifest)
        archive.writestr('classes.dex', filler or b'dex')
    return buffer.getvalue()


def fake_ipa(version='0.1.0', build='1', bundle='co.prueba.app', filler=b''):
    """IPA mínimo para las pruebas: un ZIP con Payload/App.app/Info.plist."""
    plist = plistlib.dumps({
        'CFBundleIdentifier': bundle, 'CFBundleShortVersionString': version, 'CFBundleVersion': build,
    }, fmt=plistlib.FMT_BINARY)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w') as archive:
        archive.writestr('Payload/App.app/Info.plist', plist)
        archive.writestr('Payload/App.app/App', filler or b'binario')
    return buffer.getvalue()


def iso(moment=None):
    return (moment or datetime.utcnow()).strftime('%Y-%m-%dT%H:%M:%SZ')


@tagged('post_install', '-at_install')
class TestFieldForce(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.executive = new_test_user(
            cls.env, login='ff_ejecutivo', name='Ejecutivo Prueba',
            groups='sales_team.group_sale_salesman,odone_field_force.group_ff_executive')
        cls.customer = cls.env['res.partner'].create({
            'name': 'Cadena Prueba', 'is_company': True, 'user_id': cls.executive.id,
        })
        cls.pdv = cls.env['res.partner'].create({
            'name': 'Cadena Prueba - Calle 80', 'parent_id': cls.customer.id, 'type': 'delivery',
            'ff_is_pos': True, 'partner_latitude': PDV_LAT, 'partner_longitude': PDV_LNG, 'ff_radius_m': 100,
        })
        cls.pdv2 = cls.env['res.partner'].create({
            'name': 'Cadena Prueba - Centro', 'parent_id': cls.customer.id, 'type': 'delivery',
            'ff_is_pos': True, 'partner_latitude': 4.60, 'partner_longitude': -74.07,
        })
        cls.product = cls.env['product.product'].create({
            'name': 'Producto de campo', 'default_code': 'FF-001', 'list_price': 1000, 'sale_ok': True,
        })
        cls.product2 = cls.env['product.product'].create({
            'name': 'Otro producto de campo', 'default_code': 'FF-002', 'list_price': 2500, 'sale_ok': True,
        })
        cls.field_user = cls.env['ff.field.user'].create({
            'name': 'Mercaderista Prueba', 'document': 'TEST1010', 'role': 'merchandiser', 'new_pin': '1234',
        })
        cls.today = fields.Date.today()
        cls.route = cls.env['ff.route'].create({
            'field_user_id': cls.field_user.id, 'date_from': cls.today, 'date_to': cls.today,
            'line_ids': [(0, 0, {'partner_id': cls.pdv.id, 'sun': True})],
        })
        cls.route.action_confirm()
        cls.visit = cls.route.visit_ids

    # ------------------------------------------------------------------
    # utilidades
    # ------------------------------------------------------------------
    def _open(self, url, **kwargs):
        """Petición HTTP que ve lo que la prueba acaba de escribir y cuyo efecto ve la prueba."""
        self.env.flush_all()
        response = self.url_open(url, **kwargs)
        self.env.invalidate_all()
        return response

    def _login(self, document='TEST1010', pin='1234'):
        return self._open(API + '/auth/login', json={'document': document, 'pin': pin, 'device': 'prueba'})

    def _token(self):
        response = self._login()
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()['token']

    def _headers(self, token):
        return {'Authorization': 'Bearer %s' % token}

    def _push(self, token, records, sent_at=None):
        response = self._open(API + '/sync/push', headers=self._headers(token),
                                 json={'sent_at': sent_at or iso(), 'records': records})
        self.assertEqual(response.status_code, 200, response.text)
        return {result['uuid']: result for result in response.json()['results']}

    def _record(self, record_type, data, when=None):
        return {'uuid': str(uuid.uuid4()), 'type': record_type, 'time': iso(when), 'data': data}

    def _checkin(self, lat=PDV_LAT, lng=PDV_LNG, when=None, **extra):
        return self._record('checkin', dict(
            {'visit_id': self.visit.id, 'lat': lat, 'lng': lng, 'accuracy': 12.0}, **extra), when)

    def _checkout(self, when=None):
        return self._record('checkout', {
            'visit_id': self.visit.id, 'lat': PDV_LAT, 'lng': PDV_LNG, 'accuracy': 15.0}, when)

    # ------------------------------------------------------------------
    # acceso
    # ------------------------------------------------------------------
    def test_01_login_and_lock(self):
        self.assertTrue(self.field_user.has_pin)
        self.assertNotIn('1234', self.field_user.sudo().pin_hash)

        response = self._login(pin='0000')
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json()['code'], 'invalid_credentials')
        self.assertEqual(self.field_user.failed_attempts, 1)

        for _attempt in range(4):
            response = self._login(pin='0000')
        self.assertEqual(response.status_code, 423)
        self.assertEqual(response.json()['code'], 'user_locked')
        # Bloqueado: ni con el PIN correcto entra
        self.assertEqual(self._login().status_code, 423)

        self.field_user.action_unlock()
        response = self._login()
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['token'])
        self.assertEqual(self._login(document='TEST9999').status_code, 401)

    def test_02_token_required_and_inactive_user(self):
        self.assertEqual(self._open(API + '/sync/pull').status_code, 401)
        self.assertEqual(self._open(API + '/sync/pull', headers=self._headers('no-existe')).status_code, 401)

        token = self._token()
        self.assertEqual(self._open(API + '/sync/pull', headers=self._headers(token)).status_code, 200)

        self.field_user.active = False
        response = self._open(API + '/sync/pull', headers=self._headers(token))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()['code'], 'user_inactive')
        self.assertEqual(self._login().status_code, 403)

    def test_03_logout_revokes_token(self):
        token = self._token()
        self.assertEqual(self._open(API + '/auth/logout', headers=self._headers(token), method='POST').status_code, 200)
        self.assertEqual(self._open(API + '/sync/pull', headers=self._headers(token)).status_code, 401)

    # ------------------------------------------------------------------
    # pull
    # ------------------------------------------------------------------
    def test_10_pull_snapshot_and_etag(self):
        token = self._token()
        response = self._open(API + '/sync/pull', headers=self._headers(token))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['profile']['name'], 'Mercaderista Prueba')
        self.assertEqual([visit['id'] for visit in data['visits']], [self.visit.id])
        pdv = data['pdvs'][0]
        self.assertEqual(pdv['id'], self.pdv.id)
        self.assertEqual(pdv['customer'], 'Cadena Prueba')
        self.assertAlmostEqual(pdv['lat'], PDV_LAT, places=5)
        self.assertEqual(pdv['radius_m'], 100)
        self.assertTrue(pdv['checklist_before_id'])
        self.assertTrue(pdv['checklist_after_id'])
        self.assertIn(self.product.id, [product['id'] for product in data['products']])
        self.assertEqual(len(data['checklists']), 2)
        self.assertTrue(any(reason['kind'] == 'not_done' for reason in data['reasons']))
        self.assertFalse(data['config']['consent_ok'])

        # Sin cambios: 304 y sin cuerpo
        etag = response.headers['ETag']
        again = self._open(API + '/sync/pull', headers=dict(self._headers(token), **{'If-None-Match': etag}))
        self.assertEqual(again.status_code, 304)

        # Un portafolio en el cliente limita los productos del punto
        self.customer.ff_portfolio_product_ids = self.product2
        data = self._open(API + '/sync/pull', headers=dict(
            self._headers(token), **{'If-None-Match': etag})).json()
        self.assertEqual(data['pdvs'][0]['portfolio'], [self.product2.id])
        self.assertEqual([product['id'] for product in data['products']], [self.product2.id])

    def test_12_packaged_app_access(self):
        """La app empaquetada llama desde otro origen y manda la huella como parámetro."""
        token = self._token()
        origin = {'Origin': 'https://localhost'}
        response = self._open(API + '/sync/pull', headers=dict(self._headers(token), **origin))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get('Access-Control-Allow-Origin'), '*')
        etag = response.json()['etag']

        again = self._open(API + '/sync/pull?etag=' + etag, headers=dict(self._headers(token), **origin))
        self.assertEqual(again.status_code, 200)
        self.assertTrue(again.json()['unchanged'])
        self.assertNotIn('visits', again.json())

        # Consulta previa del navegador antes de un POST con token y JSON
        preflight = self._open(API + '/sync/push', method='OPTIONS', headers=dict(origin, **{
            'Access-Control-Request-Method': 'POST',
            'Access-Control-Request-Headers': 'authorization,content-type'}))
        self.assertEqual(preflight.status_code, 204)
        self.assertEqual(preflight.headers.get('Access-Control-Allow-Origin'), '*')
        allowed = preflight.headers.get('Access-Control-Allow-Headers', '').lower()
        self.assertIn('authorization', allowed)
        self.assertIn('content-type', allowed)

        # Los errores también deben llegar legibles a la app (si no, parecerían falta de red)
        denied = self._open(API + '/sync/pull', headers=origin)
        self.assertEqual(denied.status_code, 401)
        self.assertEqual(denied.headers.get('Access-Control-Allow-Origin'), '*')
        login = self._open(API + '/auth/login', json={'document': 'TEST1010', 'pin': '0000'}, headers=origin)
        self.assertEqual(login.status_code, 401)
        self.assertEqual(login.headers.get('Access-Control-Allow-Origin'), '*')

    def test_11_pull_only_own_visits(self):
        other = self.env['ff.field.user'].create({
            'name': 'Otra Persona', 'document': 'TEST2020', 'role': 'promoter', 'new_pin': '4321'})
        token = self._login('TEST2020', '4321').json()['token']
        data = self._open(API + '/sync/pull', headers=self._headers(token)).json()
        self.assertEqual(data['visits'], [])
        # y no puede registrar sobre la visita de otra persona
        record = self._checkin()
        result = self._push(token, [record])[record['uuid']]
        self.assertEqual(result['status'], 'rejected')
        self.assertEqual(self.visit.state, 'planned')
        self.assertTrue(other)

    # ------------------------------------------------------------------
    # push
    # ------------------------------------------------------------------
    def test_20_full_visit_creates_replenishment(self):
        token = self._token()
        start = datetime.utcnow().replace(microsecond=0) - timedelta(minutes=45)
        before = self.env.ref('odone_field_force.checklist_before_default')
        yes_no, selection, number, _text = before.question_ids

        workday = self._record('workday_start', {
            'date': fields.Date.to_string(self.today), 'lat': PDV_LAT, 'lng': PDV_LNG, 'accuracy': 10}, start)
        consent = self._record('consent', {'policy_version': '1'}, start)
        checkin = self._checkin(when=start, distance_m=3.0)
        answers = self._record('answers', {'visit_id': self.visit.id, 'stage': 'before', 'answers': [
            {'question_id': yes_no.id, 'value': True},
            {'question_id': selection.id, 'value': 'Desordenada'},
            {'question_id': number.id, 'value': 6},
        ]}, start + timedelta(minutes=5))
        stockouts = self._record('stockouts', {'visit_id': self.visit.id, 'lines': [
            {'product_id': self.product.id, 'kind': 'total', 'qty': 12},
            {'product_id': self.product2.id, 'kind': 'low', 'qty': 6},
            {'product_id': self.product2.id, 'kind': 'excess', 'qty': 0},
        ]}, start + timedelta(minutes=10))
        checkout = self._checkout(start + timedelta(minutes=40))
        batch = [workday, consent, checkin, answers, stockouts, checkout]

        results = self._push(token, batch)
        self.assertEqual({result['status'] for result in results.values()}, {'accepted'}, results)

        visit = self.visit
        self.assertEqual(visit.state, 'done')
        self.assertEqual(visit.duration_min, 40)
        self.assertFalse(visit.out_of_geofence)
        self.assertFalse(visit.is_suspicious)
        self.assertLess(visit.checkin_distance_m, 5)
        self.assertEqual(visit.checkin_distance_app_m, 3.0)
        self.assertEqual(visit.checkin_time, start)
        self.assertEqual(len(visit.answer_ids), 3)
        self.assertEqual(visit.answer_ids.filtered(lambda a: a.question_id == yes_no).value, 'Sí')
        self.assertEqual(visit.answer_ids.filtered(lambda a: a.question_id == number).value_number, 6)

        self.assertEqual(self.field_user.consent_version, '1')
        self.assertTrue(self.env['ff.workday'].search([('field_user_id', '=', self.field_user.id)]))

        # Orden de surtido + pedido sugerido para el ejecutivo del cliente
        replenishment = visit.replenishment_ids
        self.assertEqual(len(replenishment), 1)
        self.assertEqual(replenishment.executive_id, self.executive)
        self.assertFalse(replenishment.no_executive)
        self.assertEqual(len(replenishment.stockout_ids), 2, "El sobreinventario no genera surtido")
        order = replenishment.sale_order_id
        self.assertEqual(order.state, 'draft')
        self.assertEqual(order.partner_id, self.customer)
        self.assertEqual(order.partner_shipping_id, self.pdv)
        self.assertEqual(order.user_id, self.executive)
        self.assertEqual(order.ff_origin, 'replenishment')
        self.assertEqual(order.create_uid, self.env.ref('base.public_user'))
        self.assertEqual(
            {line.product_id: line.product_uom_qty for line in order.order_line},
            {self.product: 12, self.product2: 6})
        self.assertTrue(order.activity_ids.filtered(lambda a: a.user_id == self.executive))

        # Reenvío por un corte de red: duplicado, sin crear nada más
        results = self._push(token, batch)
        self.assertEqual({result['status'] for result in results.values()}, {'duplicate'})
        self.assertEqual(len(visit.replenishment_ids), 1)
        self.assertEqual(self.env['sale.order'].search_count([('ff_visit_id', '=', visit.id)]), 1)

        # El ejecutivo confirma el pedido -> la orden de surtido queda atendida
        order.with_user(self.executive).action_confirm()
        self.assertEqual(replenishment.state, 'order_confirmed')
        self.assertTrue(replenishment.closed_date)

    def test_21_out_of_geofence_and_clock(self):
        token = self._token()
        record = self._checkin(lat=FAR_LAT, lng=FAR_LNG)
        self.assertEqual(self._push(token, [record])[record['uuid']]['status'], 'accepted')
        visit = self.visit
        self.assertEqual(visit.state, 'in_progress', "Fuera de geocerca no detiene la visita")
        self.assertTrue(visit.out_of_geofence)
        self.assertAlmostEqual(visit.checkin_distance_m, 1000, delta=20)
        self.assertEqual(visit.review_state, 'pending')
        self.assertTrue(visit.needs_review)
        self.assertFalse(visit.is_suspicious)

        # Reloj del teléfono 30 minutos atrasado al sincronizar el check-out
        behind = datetime.utcnow() - timedelta(minutes=30)
        record = self._checkout(when=behind)
        self._push(token, [record], sent_at=iso(behind))
        self.assertEqual(visit.state, 'done')
        self.assertTrue(visit.is_suspicious)
        self.assertIn('Reloj', visit.suspicious_reason)

        visit.action_review_approve()
        self.assertFalse(visit.needs_review)

    def test_22_rejected_record_does_not_block_queue(self):
        token = self._token()
        orphan = self._record('checkout', {'visit_id': self.visit.id, 'lat': PDV_LAT, 'lng': PDV_LNG})
        bad_qty = self._record('stockouts', {'visit_id': self.visit.id, 'lines': [
            {'product_id': self.product.id, 'kind': 'total', 'qty': 0}]})
        unknown = self._record('teleport', {})
        no_uuid = {'uuid': 'x', 'type': 'checkin', 'time': iso(), 'data': {}}
        checkin = self._checkin()
        results = self._push(token, [orphan, unknown, no_uuid, checkin, bad_qty])
        self.assertEqual(results[orphan['uuid']]['status'], 'rejected')
        self.assertIn('check-in', results[orphan['uuid']]['message'])
        self.assertEqual(results[unknown['uuid']]['status'], 'rejected')
        self.assertEqual(results['x']['status'], 'rejected')
        self.assertEqual(results[checkin['uuid']]['status'], 'accepted')
        self.assertEqual(results[bad_qty['uuid']]['status'], 'rejected')
        self.assertEqual(self.visit.state, 'in_progress')
        log = self.env['ff.sync.record'].search([('uuid', '=', orphan['uuid'])])
        self.assertEqual(log.state, 'rejected')

        # Un rechazado se puede reenviar: ya con check-in, el check-out entra
        results = self._push(token, [orphan])
        self.assertEqual(results[orphan['uuid']]['status'], 'accepted')
        self.assertEqual(self.visit.state, 'done')
        self.assertEqual(log.state, 'accepted')

    def test_23_not_done(self):
        token = self._token()
        reason = self.env.ref('odone_field_force.reason_closed')
        record = self._record('not_done', {
            'visit_id': self.visit.id, 'reason_id': reason.id, 'note': 'Cerrado por inventario',
            'lat': PDV_LAT, 'lng': PDV_LNG})
        self.assertEqual(self._push(token, [record])[record['uuid']]['status'], 'accepted')
        self.assertEqual(self.visit.state, 'not_done')
        self.assertEqual(self.visit.not_done_reason_id, reason)

        missing = self._record('not_done', {'visit_id': self.visit.id, 'reason_id': 0})
        self.assertEqual(self._push(token, [missing])[missing['uuid']]['status'], 'rejected')

    def test_24_no_executive_and_own_point(self):
        marketing = new_test_user(self.env, login='ff_mercadeo', groups='odone_field_force.group_ff_marketing')
        self.env.company.ff_marketing_user_id = marketing
        # Odoo copia el vendedor del cliente al punto al crearlo: se quita de los dos
        (self.customer | self.pdv).user_id = False
        token = self._token()
        self._push(token, [
            self._checkin(),
            self._record('stockouts', {'visit_id': self.visit.id, 'lines': [
                {'product_id': self.product.id, 'kind': 'total', 'qty': 3}]}),
            self._checkout(),
        ])
        replenishment = self.visit.replenishment_ids
        self.assertTrue(replenishment.no_executive)
        self.assertEqual(replenishment.executive_id, marketing)
        self.assertEqual(replenishment.sale_order_id.user_id, marketing)

        # Punto propio: orden de surtido sin pedido de venta
        self.pdv2.ff_own_point = True
        visit = self.env['ff.visit'].create({
            'field_user_id': self.field_user.id, 'partner_id': self.pdv2.id,
            'planned_date': self.today, 'state': 'done'})
        self.env['ff.stockout'].create({
            'visit_id': visit.id, 'product_id': self.product.id, 'kind': 'low', 'qty_to_order': 4})
        own = self.env['ff.replenishment']._generate_for_visit(visit)
        self.assertTrue(own.own_point)
        self.assertFalse(own.sale_order_id)

    def test_25_discard_replenishment(self):
        token = self._token()
        self._push(token, [
            self._checkin(),
            self._record('stockouts', {'visit_id': self.visit.id, 'lines': [
                {'product_id': self.product.id, 'kind': 'total', 'qty': 3}]}),
            self._checkout(),
        ])
        replenishment = self.visit.replenishment_ids
        with self.assertRaises(UserError):
            replenishment.action_discard()
        replenishment.cancel_reason_id = self.env.ref('odone_field_force.reason_discard_no_buy')
        replenishment.action_discard()
        self.assertEqual(replenishment.state, 'discarded')
        self.assertEqual(replenishment.sale_order_id.state, 'cancel')

    # ------------------------------------------------------------------
    # fotos
    # ------------------------------------------------------------------
    def test_30_photo_upload(self):
        token = self._token()
        photo_uuid = str(uuid.uuid4())
        form = {'uuid': photo_uuid, 'visit_id': str(self.visit.id), 'stage': 'checkin',
                'lat': str(PDV_LAT), 'lng': str(PDV_LNG), 'taken_at': iso()}
        files = {'file': ('foto.png', PNG, 'image/png')}
        response = self._open(API + '/attachments', data=form, files=files, headers=self._headers(token))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()['status'], 'accepted')
        photo = self.visit.photo_ids
        self.assertEqual(photo.stage, 'checkin')
        self.assertTrue(photo.image)
        self.assertEqual(photo.origin_field_user_id, self.field_user)

        response = self._open(API + '/attachments', data=form, files=files, headers=self._headers(token))
        self.assertEqual(response.json()['status'], 'duplicate')
        self.assertEqual(len(self.visit.photo_ids), 1)

        bad = dict(form, uuid=str(uuid.uuid4()), visit_id='0')
        response = self._open(API + '/attachments', data=bad, files=files, headers=self._headers(token))
        self.assertEqual(response.status_code, 422)

    # ------------------------------------------------------------------
    # planeación
    # ------------------------------------------------------------------
    def test_40_route_rules(self):
        Route = self.env['ff.route']
        # Un mercaderista no admite un segundo punto el mismo día
        second = Route.create({
            'field_user_id': self.field_user.id, 'date_from': self.today, 'date_to': self.today,
            'line_ids': [(0, 0, {'partner_id': self.pdv2.id, 'sun': True})],
        })
        with self.assertRaises(UserError):
            second.action_confirm()

        # Un supervisor sí, hasta su máximo
        supervisor = self.env['ff.field.user'].create({
            'name': 'Supervisora', 'document': 'TEST3030', 'role': 'supervisor', 'new_pin': '5555'})
        self.assertEqual(supervisor.max_visits_per_day, 5)
        route = Route.create({
            'field_user_id': supervisor.id, 'date_from': self.today, 'date_to': self.today + timedelta(days=1),
            'line_ids': [(0, 0, {'partner_id': self.pdv.id, 'sun': True}),
                         (0, 0, {'partner_id': self.pdv2.id, 'sun': True})],
        })
        route.action_confirm()
        self.assertEqual(len(route.visit_ids), 4)

        # Sin ubicación no se puede programar
        no_location = self.env['res.partner'].create({'name': 'Sin ubicación', 'ff_is_pos': True})
        route = Route.create({
            'field_user_id': supervisor.id, 'date_from': self.today, 'date_to': self.today,
            'line_ids': [(0, 0, {'partner_id': no_location.id, 'sun': True})],
        })
        with self.assertRaises(UserError):
            route.action_confirm()

        with self.assertRaises(ValidationError):
            self.field_user.new_pin = '12'
        with self.assertRaises(ValidationError):
            self.field_user.max_visits_per_day = 3

    def test_41_new_pin_closes_sessions(self):
        token = self._token()
        self.field_user.new_pin = '9876'
        self.assertEqual(self._open(API + '/sync/pull', headers=self._headers(token)).status_code, 401)
        self.assertEqual(self._login(pin='9876').status_code, 200)

    # ------------------------------------------------------------------
    # app
    # ------------------------------------------------------------------
    def test_50_app_shell(self):
        response = self._open('/ff/app')
        self.assertEqual(response.status_code, 200)
        self.assertIn('js/main.js', response.text)
        self.assertNotIn('__VERSION__', response.text)

        worker = self._open('/ff/app/sw.js')
        self.assertEqual(worker.status_code, 200)
        self.assertEqual(worker.headers.get('Service-Worker-Allowed'), '/ff/app')
        self.assertIn('/odone_field_force/static/app/js/store.js', worker.text)
        self.assertNotIn('__ASSETS__', worker.text)

        manifest = self._open('/ff/app/manifest.webmanifest')
        self.assertEqual(manifest.json()['start_url'], '/ff/app')

    # ------------------------------------------------------------------
    # distribución de la app Android
    # ------------------------------------------------------------------
    def test_60_android_release(self):
        Release = self.env['ff.app.release']
        Release.search([]).unlink()
        token = self._token()
        ticket_url = API + '/app/ticket'

        # Sin versión publicada: el tiquete lo dice y no hay archivo
        self.assertFalse(self._open(ticket_url, headers=self._headers(token), method='POST').json()['android'])

        # Lo que no es un APK se rechaza; un APK ilegible exige escribir la versión
        with self.assertRaises(UserError):
            Release.create({'apk': base64.b64encode(b'esto no es un apk')})
        with self.assertRaises(UserError):
            Release.create({'apk': base64.b64encode(fake_apk())})
        manual = Release.create({'apk': base64.b64encode(fake_apk()), 'name': '0.1.0', 'version_code': 1})
        self.assertTrue(manual.is_current)

        # La versión se lee sola del archivo
        content = fake_apk('0.2.0', 2, 'co.com.odone.fuerzacampo', filler=b'x' * 5000)
        release = Release.create({
            'apk': base64.b64encode(content), 'apk_filename': 'app.apk', 'notes': 'Lector de código de barras'})
        self.assertEqual(release.name, '0.2.0')
        self.assertEqual(release.version_code, 2)
        self.assertEqual(release.package_name, 'co.com.odone.fuerzacampo')
        self.assertEqual(release.file_size, len(content))
        self.assertTrue(release.is_current)
        manual.invalidate_recordset()
        self.assertFalse(manual.is_current)

        # --- Nadie sin identificarse ve la versión ni baja el archivo
        page = self._open('/ff/app/android')
        self.assertEqual(page.status_code, 200)
        self.assertIn('Ingrese para descargar la app', page.text)
        self.assertNotIn('0.2.0', page.text)
        self.assertNotIn('Lector de código de barras', page.text)
        anonymous = self._open('/ff/app/android/download', allow_redirects=False)
        self.assertEqual(anonymous.status_code, 303)
        self.assertTrue(anonymous.headers['Location'].endswith('/ff/app/android'))
        self.assertEqual(self._open(ticket_url, method='POST').status_code, 401)
        self.assertEqual(self._open(API + '/app/info').status_code, 404)
        forged = '%d.9999999999.%s' % (self.field_user.id, '0' * 64)
        self.assertEqual(self._open('/ff/app/android/download?ticket=' + forged, allow_redirects=False).status_code, 303)

        # --- Usuario de campo: con su sesión recibe un enlace temporal que sí descarga
        info = self._open(ticket_url, headers=self._headers(token), method='POST').json()['android']
        self.assertEqual((info['version'], info['code'], info['notes']), ('0.2.0', 2, 'Lector de código de barras'))
        self.assertIn('/ff/app/android/download?ticket=', info['download'])
        download = self._open(info['download'])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.content, content)
        self.assertEqual(download.headers['Content-Type'], 'application/vnd.android.package-archive')
        self.assertIn('fuerza-de-campo-0.2.0.apk', download.headers['Content-Disposition'])

        # El tiquete vence, y deja de servir si inactivan a la persona
        expired = '%d.%d' % (self.field_user.id, 1000)
        expired = '%s.%s' % (expired, Release._ticket_signature(expired))
        self.assertFalse(Release._check_ticket(expired))
        ticket = info['download'].split('ticket=')[1]
        self.assertTrue(Release._check_ticket(ticket))
        self.field_user.active = False
        self.assertEqual(self._open(info['download'], allow_redirects=False).status_code, 303)
        self.field_user.active = True

        # La app instalada se entera de la versión por la descarga de la jornada
        token = self._token()
        config = self._open(API + '/sync/pull', headers=self._headers(token)).json()['config']
        self.assertEqual(config['android']['code'], 2)
        self.assertNotIn('download', config['android'])

        # --- Usuario de Odoo con sesión: ve la página completa y descarga directo
        new_test_user(self.env, login='ff_oficina', groups='odone_field_force.group_ff_executive')
        self.env.flush_all()
        self.authenticate('ff_oficina', 'ff_oficina')
        page = self._open('/ff/app/android')
        self.assertIn('0.2.0', page.text)
        self.assertIn('Lector de código de barras', page.text)
        self.assertNotIn('Ingrese para descargar la app', page.text)
        self.assertEqual(self._open('/ff/app/android/download').content, content)

        # Despublicar la nueva vuelve a entregar la anterior
        release.published = False
        self.assertIn('0.1.0', self._open('/ff/app/android').text)

    # ------------------------------------------------------------------
    # distribución de la app de iPhone (archivo de pruebas, sin firmar)
    # ------------------------------------------------------------------
    def test_61_ios_release(self):
        Release = self.env['ff.app.release']
        Release.search([]).unlink()
        ticket_url = API + '/app/ticket'
        apk = fake_apk('0.2.0', 2, 'co.com.odone.fuerzacampo')
        android = Release.create({'apk': base64.b64encode(apk), 'apk_filename': 'app.apk'})
        self.assertEqual(android.platform, 'android')

        # La plataforma y la versión se leen del .ipa; un ZIP cualquiera se rechaza
        ipa = fake_ipa('0.1.0', '7', 'co.com.odone.fuerzacampo', filler=b'y' * 3000)
        ios = Release.create({'apk': base64.b64encode(ipa), 'apk_filename': 'app.ipa'})
        self.assertEqual((ios.platform, ios.name, ios.version_code), ('ios', '0.1.0', 7))
        self.assertEqual(ios.package_name, 'co.com.odone.fuerzacampo')
        self.assertIn('iPhone', ios.display_name)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, 'w') as archive:
            archive.writestr('hola.txt', 'no es una app')
        with self.assertRaises(UserError):
            Release.create({'apk': base64.b64encode(buffer.getvalue())})

        # Cada plataforma tiene su versión vigente; la de iPhone no tapa la de Android
        android.invalidate_recordset()
        self.assertTrue(android.is_current)
        self.assertTrue(ios.is_current)
        self.assertEqual(Release._current(), android)
        self.assertEqual(Release._current('ios'), ios)

        # --- Sin identificarse no hay archivo ni rastro de la versión
        page = self._open('/ff/app/android')
        self.assertNotIn('ios/download?ticket', page.text)
        anonymous = self._open('/ff/app/ios/download', allow_redirects=False)
        self.assertEqual(anonymous.status_code, 303)
        self.assertTrue(anonymous.headers['Location'].endswith('/ff/app/android'))

        # --- Usuario de campo: el tiquete trae las dos plataformas, cada una con su enlace
        token = self._token()
        data = self._open(ticket_url, headers=self._headers(token), method='POST').json()
        self.assertEqual((data['android']['version'], data['ios']['version'], data['ios']['code']), ('0.2.0', '0.1.0', 7))
        self.assertIn('/ff/app/ios/download?ticket=', data['ios']['download'])
        download = self._open(data['ios']['download'])
        self.assertEqual(download.status_code, 200)
        self.assertEqual(download.content, ipa)
        self.assertIn('fuerza-de-campo-0.1.0.ipa', download.headers['Content-Disposition'])
        self.assertEqual(self._open(data['android']['download']).content, apk)

        # La app instalada en Android no confunde la versión de iPhone con una actualización
        config = self._open(API + '/sync/pull', headers=self._headers(token)).json()['config']
        self.assertEqual(config['android']['code'], 2)

        # --- Usuario de Odoo con sesión: ve el bloque de iPhone y descarga directo
        new_test_user(self.env, login='ff_oficina_ios', groups='odone_field_force.group_ff_executive')
        self.env.flush_all()
        self.authenticate('ff_oficina_ios', 'ff_oficina_ios')
        page = self._open('/ff/app/android')
        self.assertIn('Descargar para iPhone', page.text)
        self.assertIn('/ff/app/ios/download', page.text)
        self.assertEqual(self._open('/ff/app/ios/download').content, ipa)

        # Sin versión de iPhone publicada: el archivo no existe y Android sigue igual
        ios.published = False
        self.assertEqual(self._open('/ff/app/ios/download').status_code, 404)
        self.assertEqual(self._open('/ff/app/android/download').content, apk)
