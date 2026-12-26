# -*- coding: utf-8 -*-
import json
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged


@tagged('post_install', '-at_install', 'safra_kiss')
class TestKissHttp(HttpCase):
    """La API se usa por HTTP con API key (Bearer), como lo hará el ERPConnector de KISS."""

    def setUp(self):
        super().setUp()
        self.usuario = self.env['res.users'].create({
            'name': 'KISS Integración', 'login': 'kiss_api_test',
            'group_ids': [(6, 0, [self.env.ref('safra_kiss.group_safra_kiss_api').id, self.env.ref('base.group_user').id])]})
        self.key = self.env['res.users.apikeys'].with_user(self.usuario).sudo()._generate(
            None, 'KISS', fields.Datetime.now() + timedelta(days=365))

    def _post(self, url, body):
        return self.url_open(url, data=json.dumps(body), headers={
            'Authorization': 'Bearer %s' % self.key, 'Content-Type': 'application/json'})

    def test_json2_y_orderlist(self):
        r = self._post('/json/2/safra.kiss.api/ordenes_pendientes', {'dias_atras': 15})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIsInstance(r.json(), list)
        r = self._post('/kiss/order/OrderList', {'DocNum': []})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), [])
        # Error de negocio → 422 (KISS no lo reintenta)
        r = self._post('/json/2/safra.kiss.api/emitir_produccion', {'docentry': 999999, 'lineas': [], 'request_id': 'x1'})
        self.assertEqual(r.status_code, 422, r.text)
        self.assertIn('NOT_FOUND', r.text)
        # Sin API key → 401
        r = self.url_open('/kiss/order/OrderList', data='{}', headers={'Content-Type': 'application/json'})
        self.assertEqual(r.status_code, 401)
