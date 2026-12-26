# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.safra_mrp_cotizador.tests.common import SafraPersianaCommon


@tagged('post_install', '-at_install', 'safra_kiss')
class TestKissApi(SafraPersianaCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.api = cls.env['safra.kiss.api']
        cls.bodega = cls.warehouse.lot_stock_id
        cls.bodega.safra_codigo_sap = 'T10004'
        cls.mesa = cls.env['stock.location'].create({
            'name': 'Mesa 1', 'location_id': cls.bodega.id, 'safra_codigo_sap': 'T10013-1', 'safra_kiss_maquina': 'TMESA-01'})
        cls.lote = cls.env['stock.lot'].create({'name': 'R-55871', 'product_id': cls.tela.id, 'safra_ancho_m': 2.5})
        cls.env['stock.quant']._update_available_quantity(cls.tela, cls.bodega, 30.0, lot_id=cls.lote)
        cls.order = cls._pedido_confirmado(cls._cotizacion(ancho=1.5, alto=2.0, cantidad=2))
        cls.mo = cls.env['mrp.production'].search([('sale_line_id', '=', cls.order.order_line.id)])

    def test_01_pendientes_y_order_list(self):
        self.assertEqual(self.mo.safra_kiss_estado, 'pendiente')
        self.assertIn(self.order.id, self.api.ordenes_pendientes())
        dto = self.api.order_list([self.order.id])[0]
        self.assertEqual(dto['DocNum'], self.order.id)
        self.assertEqual(dto['CardName'], 'Decoraciones XYZ')
        linea = dto['DocumentLines'][0]
        self.assertEqual(linea['ItemCode'], 'ZTP00001')
        self.assertAlmostEqual(linea['Width1'], 1.5)
        self.assertEqual(linea['U_TelaPersiana'], 'ZT0504063')
        po = linea['productionOrder']
        self.assertEqual(po['AbsoluteEntry'], self.mo.id)
        pieza = po['ProductionOrderLines'][0]
        self.assertEqual(pieza['ItemNo'], 'ZT0504063')
        self.assertAlmostEqual(pieza['U_Ancho'], 1.5)
        self.assertAlmostEqual(pieza['U_Alto'], 2.0)
        self.assertTrue(pieza['U_TipoCorte'].startswith('TE-'))
        self.assertEqual(pieza['Warehouse'], 'T10004')

    def test_02_marcar_integrada(self):
        self.api.marcar_integrada([self.order.id], request_id='int-1')
        self.assertEqual(self.mo.safra_kiss_estado, 'integrada')
        self.assertNotIn(self.order.id, self.api.ordenes_pendientes())

    def test_03_consumo_idempotente(self):
        pieza = self.mo.move_raw_ids.filtered(lambda m: m.safra_tipo_pieza == 'tela')
        linea = {'tipo_corte': pieza.safra_tipo_corte, 'lote': 'R-55871', 'cantidad': 2.05, 'bodega': 'T10004'}
        r1 = self.api.emitir_produccion(self.mo.id, [linea], etapa='CUTTING', request_id='cut-1')
        r2 = self.api.emitir_produccion(self.mo.id, [linea], etapa='CUTTING', request_id='cut-1')
        self.assertEqual(r1, r2, 'El reintento devuelve la misma respuesta')
        self.assertEqual(len(pieza.move_line_ids.filtered('picked')), 1, 'El reintento no duplica el consumo')
        self.assertAlmostEqual(sum(pieza.move_line_ids.mapped('quantity')), 2.05, places=3)
        self.assertEqual(pieza.move_line_ids.lot_id, self.lote)

    def test_04_lote_sin_stock_error_definitivo(self):
        pieza = self.mo.move_raw_ids.filtered(lambda m: m.safra_tipo_pieza == 'tela')
        with patch.object(type(self.env['safra.kiss.log']), '_registrar_error') as reg:
            with self.assertRaises(UserError) as e:
                self.api.emitir_produccion(self.mo.id, [{'tipo_corte': pieza.safra_tipo_corte, 'lote': 'R-55871',
                                                         'cantidad': 99.0, 'bodega': 'T10004'}], request_id='cut-x')
            self.assertTrue(reg.called)
        self.assertTrue(str(e.exception).startswith('LOT_NO_STOCK'))

    def test_05_entrada_retazo_con_dimensiones(self):
        res = self.api.entrada([{'item_code': 'ZT0504063', 'bodega': 'T10004', 'lote': 'BR-55871-1', 'lote_origen': 'R-55871',
                                 'cantidad': 1.2, 'ancho': 2.5, 'alto': 1.2}], tipo='retazo', request_id='br-1')
        lot = self.env['stock.lot'].browse(res['lotes'][0]['lot_id'])
        self.assertTrue(lot.safra_es_retazo)
        self.assertEqual(lot.safra_lote_origen_id, self.lote)
        self.assertAlmostEqual(lot.safra_alto_m, 1.2)
        disponible = self.env['stock.quant']._get_available_quantity(self.tela, self.bodega, lot_id=lot)
        self.assertAlmostEqual(disponible, 1.2, places=3)

    def test_06_avance_termina_ot_de_corte(self):
        res = self.api.avance_etapa(self.mo.id, 'CUTTING', terminado=True, empleado='EMP-1', maquina='TMESA-01',
                                    inicio='2026-12-08T08:00:00-05:00', fin='2026-12-08T08:10:00-05:00', request_id='av-1')
        wo = self.mo.workorder_ids.filtered(lambda w: w.operation_id.safra_etapa == 'corte_tela')
        self.assertEqual(wo.state, 'done', res)
        self.assertEqual(self.mo.safra_kiss_estado, 'cortada')

    def test_07_traslado_y_aviso_a_kiss(self):
        res = self.api.solicitar_traslado('T10004', 'T10013-1', [{'item_code': 'ZT0504063', 'cantidad': 20.0, 'lote': 'R-55871'}],
                                          request_id='tr-1', estante='E-01')
        picking = self.env['stock.picking'].browse(res['picking_id'])
        self.assertEqual(picking.location_dest_id, self.mesa)
        self.assertEqual(picking.move_line_ids.lot_id, self.lote)
        self.env['ir.config_parameter'].sudo().set_param('safra_kiss.url', 'https://kiss.test')
        self.env['ir.config_parameter'].sudo().set_param('safra_kiss.client_id', '')
        with patch('odoo.addons.safra_kiss.models.safra_kiss_api.requests.request') as req:
            req.return_value.json.return_value = {'ok': True}
            req.return_value.raise_for_status.return_value = None
            picking.move_ids.picked = True
            picking.button_validate()
        self.assertEqual(picking.state, 'done')
        args, kwargs = req.call_args
        self.assertEqual(args[0], 'PATCH')
        self.assertTrue(args[1].endswith('/logistics/material'))
        self.assertEqual(kwargs['params'], {'nameOfMachine': 'TMESA-01', 'batchNum': 'R-55871', 'shelfName': 'E-01'})
        log = self.env['safra.kiss.log'].search([('metodo', '=', 'rollo_en_mesa'), ('res_id', '=', picking.id)])
        self.assertEqual(log.estado, 'ok')

    def test_08_corte_sin_reserva_y_traslado_de_un_solo_rollo(self):
        pieza = self.mo.move_raw_ids.filtered(lambda m: m.safra_tipo_pieza == 'tela')
        self.mo.action_assign()
        self.assertFalse(pieza.move_line_ids, 'Odoo no reserva rollos para piezas que corta KISS')
        otro = self.env['stock.lot'].create({'name': 'R-99999', 'product_id': self.tela.id})
        self.env['stock.quant']._update_available_quantity(self.tela, self.bodega, 50.0, lot_id=otro)
        res = self.api.solicitar_traslado('T10004', 'T10013-1', [{'item_code': 'ZT0504063', 'cantidad': 40.0, 'lote': 'R-55871'}],
                                          request_id='tr-2')
        picking = self.env['stock.picking'].browse(res['picking_id'])
        self.assertEqual(picking.move_line_ids.lot_id, self.lote, 'Solo el rollo pedido, no se completa con otro')
        self.assertAlmostEqual(sum(picking.move_line_ids.mapped('quantity')), 30.0, places=3)
