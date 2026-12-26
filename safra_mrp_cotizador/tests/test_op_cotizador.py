# -*- coding: utf-8 -*-
from odoo.tests import tagged

from .common import SafraPersianaCommon


@tagged('post_install', '-at_install', 'safra_mrp')
class TestOpCotizador(SafraPersianaCommon):

    def test_01_op_por_persiana_con_tela_medida(self):
        quote = self._cotizacion(ancho=1.5, alto=2.0, cantidad=2)
        order = self._pedido_confirmado(quote)
        sol = order.order_line
        self.assertEqual(sol.safra_quote_line_id, quote.line_ids, 'La línea de venta debe quedar enlazada a la persiana')
        mo = self.env['mrp.production'].search([('sale_line_id', '=', sol.id)])
        self.assertEqual(len(mo), 1, 'Debe existir una OP para la persiana')
        self.assertEqual(mo.safra_quote_line_id, quote.line_ids)
        tela = mo.move_raw_ids.filtered(lambda m: m.safra_tipo_pieza == 'tela')
        self.assertEqual(tela.product_id, self.tela)
        # Largo de rollo por unidad = alto × factor (1) + aumento (0) = 2.0 m; 2 unidades = 4.0 m.
        self.assertAlmostEqual(tela.product_uom_qty, 4.0, places=3)
        self.assertAlmostEqual(tela.safra_ancho_corte, 1.5, places=3)
        self.assertAlmostEqual(tela.safra_alto_corte, 2.0, places=3)
        self.assertTrue(tela.safra_tipo_corte.startswith('TE-%s-%s-' % (order.id, sol.id)))
        self.assertTrue(tela.manual_consumption)
        self.assertEqual(tela.operation_id.safra_etapa, 'corte_tela')

    def test_02_sin_costura_se_quita_la_ot(self):
        order = self._pedido_confirmado(self._cotizacion())
        mo = self.env['mrp.production'].search([('sale_line_id', '=', order.order_line.id)])
        etapas = mo.workorder_ids.mapped('operation_id.safra_etapa')
        self.assertIn('corte_tela', etapas)
        self.assertIn('ensamble', etapas)
        self.assertNotIn('costura', etapas, 'El sistema no lleva costura: su OT no debe existir')

    def test_03_recalculo_no_duplica(self):
        order = self._pedido_confirmado(self._cotizacion())
        mo = self.env['mrp.production'].search([('sale_line_id', '=', order.order_line.id)])
        antes = len(mo.move_raw_ids)
        self.assertEqual(len(mo._get_moves_raw_values()), 0, 'Con piezas ya creadas no se generan de nuevo')
        self.assertEqual(len(mo.move_raw_ids), antes)

    def test_04_pedido_sin_cotizacion_no_cambia(self):
        order = self.env['sale.order'].create({
            'partner_id': self.cliente.id,
            'order_line': [(0, 0, {'product_id': self.producto_sistema.id, 'product_uom_qty': 1})]})
        order.action_confirm()
        mo = self.env['mrp.production'].search([('sale_line_id', '=', order.order_line.id)])
        self.assertFalse(mo.move_raw_ids.filtered('safra_tipo_corte'))
