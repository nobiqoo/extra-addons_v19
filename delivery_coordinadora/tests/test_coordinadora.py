# -*- coding: utf-8 -*-
import base64
import json
from unittest.mock import MagicMock, patch

from odoo.tests import HttpCase, TransactionCase, tagged

RESP_GENERAR = b"""<?xml version="1.0" encoding="UTF-8"?>
<SOAP-ENV:Envelope xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/"><SOAP-ENV:Body>
<ns1:Guias_generarGuiaResponse xmlns:ns1="urn:x"><return><id_remision>998877</id_remision>
<codigo_remision>73940000123</codigo_remision><url_terceros>https://x</url_terceros>
<pdf_guia>JVBERi0xLjQK</pdf_guia></return></ns1:Guias_generarGuiaResponse></SOAP-ENV:Body></SOAP-ENV:Envelope>"""
RESP_ANULAR = b"""<?xml version="1.0"?><SOAP-ENV:Envelope xmlns:SOAP-ENV="http://schemas.xmlsoap.org/soap/envelope/">
<SOAP-ENV:Body><r><return>true</return></r></SOAP-ENV:Body></SOAP-ENV:Envelope>"""


def _resp(content=b'', status=200, data=None):
    r = MagicMock()
    r.content = content
    r.text = content.decode() if content else json.dumps(data)
    r.status_code = status
    r.json.return_value = data
    r.raise_for_status.return_value = None
    return r


class CoordinadoraCommon(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        co = env.ref('base.co')
        cls.city_med = env['res.city'].create({'name': 'Medellín', 'country_id': co.id})
        cls.city_bog = env['res.city'].create({'name': 'Bogotá', 'country_id': co.id})
        cls.wh = env['stock.warehouse'].search([('company_id', '=', env.company.id)], limit=1)
        cls.wh.partner_id.write({'street': 'Cr 42A 12-02', 'city': 'Bogotá', 'zip': '11001000', 'phone': '6019167676',
                                 'vat': '900134273', 'country_id': co.id})
        cls.cliente = env['res.partner'].create({'name': 'Cliente Medellín', 'street': 'Cl 10 45-20', 'city': 'Medellín',
                                                  'zip': '05001', 'phone': '3001234567', 'country_id': co.id, 'vat': '123'})
        product_delivery = env['product.product'].create({'name': 'Envío Coordinadora', 'type': 'service'})
        cls.carrier = env['delivery.carrier'].create({
            'name': 'Coordinadora', 'delivery_type': 'coordinadora', 'product_id': product_delivery.id,
            'coordinadora_modo': 'soap', 'coordinadora_id_cliente': '26158', 'coordinadora_soap_usuario': 'u',
            'coordinadora_soap_clave': 'k', 'coordinadora_nit': '900134273', 'coordinadora_push_token': 'secreto123'})
        cls.producto = env['product.product'].create({'name': 'Persiana', 'is_storable': True, 'weight': 3, 'list_price': 200000})
        env['stock.quant']._update_available_quantity(cls.producto, cls.wh.lot_stock_id, 5)
        cls.picking = env['stock.picking'].create({
            'picking_type_id': cls.wh.out_type_id.id, 'partner_id': cls.cliente.id, 'carrier_id': cls.carrier.id,
            'location_id': cls.wh.lot_stock_id.id, 'location_dest_id': env.ref('stock.stock_location_customers').id,
            'move_ids': [(0, 0, {'product_id': cls.producto.id, 'product_uom_qty': 2, 'product_uom': cls.producto.uom_id.id,
                                 'location_id': cls.wh.lot_stock_id.id,
                                 'location_dest_id': env.ref('stock.stock_location_customers').id})]})
        cls.picking.action_confirm()
        cls.picking.action_assign()


@tagged('post_install', '-at_install', 'coordinadora')
class TestCoordinadora(CoordinadoraCommon):

    def test_01_dane(self):
        self.assertEqual(self.carrier._coordinadora_dane(self.cliente), '05001000')

    def test_02_generar_guia_soap(self):
        with patch('odoo.addons.delivery_coordinadora.models.coordinadora_request.requests.post',
                   return_value=_resp(RESP_GENERAR)) as post:
            res = self.carrier.coordinadora_send_shipping(self.picking)
        self.assertEqual(res[0]['tracking_number'], '73940000123')
        cuerpo = post.call_args.kwargs['data'].decode()
        self.assertIn('Guias_generarGuia', cuerpo)
        self.assertIn('<ciudad_destinatario xsi:type="xsd:string">05001000</ciudad_destinatario>', cuerpo)
        self.assertIn('<id_cliente xsi:type="xsd:int">26158</id_cliente>', cuerpo)
        self.assertTrue(self.env['ir.attachment'].search([('res_model', '=', 'stock.picking'), ('res_id', '=', self.picking.id),
                                                          ('name', '=', 'Coordinadora-73940000123.pdf')]))

    def test_03_anular_guia_soap(self):
        self.picking.carrier_tracking_ref = '73940000123'
        with patch('odoo.addons.delivery_coordinadora.models.coordinadora_request.requests.post',
                   return_value=_resp(RESP_ANULAR)) as post:
            self.carrier.coordinadora_cancel_shipment(self.picking)
        self.assertIn('Guias_anularGuia', post.call_args.kwargs['data'].decode())
        self.assertFalse(self.picking.carrier_tracking_ref)
        self.assertEqual(self.picking.coordinadora_estado, 'Anulada')

    def test_04_suite_crear_guia_y_cotizar(self):
        self.carrier.write({'coordinadora_modo': 'suite', 'coordinadora_client_id': 'id', 'coordinadora_client_secret': 's',
                            'coordinadora_id_proceso': '31228'})
        respuestas = [_resp(data={'access_token': 'tok', 'expires_in': '3599'}),
                      _resp(data={'isError': False, 'data': {'codigoRemision': '73940000999'}}),
                      _resp(data={'isError': False, 'data': {'base64': 'JVBERi0xLjQK'}})]
        with patch('odoo.addons.delivery_coordinadora.models.coordinadora_request.requests.post', side_effect=respuestas) as post:
            res = self.carrier.coordinadora_send_shipping(self.picking)
        self.assertEqual(res[0]['tracking_number'], '73940000999')
        cuerpo = post.call_args_list[1].kwargs['json']
        self.assertEqual(cuerpo['datosDestinatario']['codigoCiudadDestinatario'], '05001000')
        self.assertEqual(cuerpo['idProceso'], 31228)


@tagged('post_install', '-at_install', 'coordinadora')
class TestCoordinadoraWebhook(HttpCase):

    def test_push_tracking(self):
        env = self.env
        product_delivery = env['product.product'].create({'name': 'Envío', 'type': 'service'})
        carrier = env['delivery.carrier'].create({'name': 'Coordinadora', 'delivery_type': 'coordinadora',
                                                  'product_id': product_delivery.id, 'coordinadora_push_token': 'secreto123'})
        wh = env['stock.warehouse'].search([('company_id', '=', env.company.id)], limit=1)
        picking = env['stock.picking'].create({'picking_type_id': wh.out_type_id.id, 'carrier_id': carrier.id,
                                               'carrier_tracking_ref': '73949999999',
                                               'location_id': wh.lot_stock_id.id,
                                               'location_dest_id': env.ref('stock.stock_location_customers').id})
        datos = {'tracking_number': '73949999999', 'comment': 'ENTREGADA', 'codigo': '6', 'fecha': '2026-12-09', 'hora': '13:51:43.45'}
        cuerpo = json.dumps({'message': {'data': base64.b64encode(json.dumps(datos).encode()).decode()}})
        r = self.url_open('/coordinadora/push/tracking?token=malo', data=cuerpo, headers={'Content-Type': 'application/json'})
        self.assertEqual(r.status_code, 401)
        r = self.url_open('/coordinadora/push/tracking?token=secreto123', data=cuerpo, headers={'Content-Type': 'application/json'})
        self.assertEqual(r.status_code, 200, r.text)
        picking.invalidate_recordset()
        self.assertTrue(picking.coordinadora_entregada)
        self.assertEqual(picking.coordinadora_evento_ids.codigo, '6')
