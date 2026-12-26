# -*- coding: utf-8 -*-
from odoo.tests import tagged

from .common import SafraCommon


@tagged('post_install', '-at_install', 'safra')
class TestArchivarBidireccional(SafraCommon):
    """9-nov: archivar el producto archiva su línea en Referencias y al revés."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tela_b = cls.env['safra.fabric'].create({'code': 'ZT-B', 'name': 'Tela B Prueba'})
        cls.solo = cls._color(cls.tela, 'ZTSOLO', 'Solo Prueba')
        cls.doble = cls._color(cls.tela, 'ZTDOBLE', 'Doble Prueba')
        cls.doble_b = cls.env['safra.fabric.color'].create(
            {'fabric_id': cls.tela_b.id, 'product_tmpl_id': cls.doble.product_tmpl_id.id})

    def test_producto_archiva_y_reactiva_sus_lineas(self):
        manual = self.env['safra.fabric.color'].create(
            {'fabric_id': self.tela_b.id, 'product_tmpl_id': self.solo.product_tmpl_id.id, 'active': False})
        self.solo.product_tmpl_id.action_archive()
        self.assertFalse(self.solo.active)
        self.assertEqual(self.solo.archivado_por, 'producto')
        self.solo.product_tmpl_id.action_unarchive()
        self.assertTrue(self.solo.active)
        self.assertFalse(self.solo.archivado_por)
        # La que se archivó a mano en Referencias no se reactiva.
        self.assertFalse(manual.active)

    def test_archivar_la_linea_no_archiva_el_producto(self):
        # 24-nov (hallazgos R-027/R-028): archivar la línea solo la quita del
        # portal; el producto sigue activo y la línea sigue en la referencia.
        self.solo.action_archive()
        self.assertTrue(self.solo.product_tmpl_id.active)
        self.assertIn(self.solo, self.tela.with_context(active_test=False).linea_todas_ids)
        # Activar la línea activa el producto si estaba archivado.
        self.solo.product_tmpl_id.with_context(safra_sync_activo=True).write({'active': False})
        self.solo.action_unarchive()
        self.assertTrue(self.solo.product_tmpl_id.active)

    def test_referencia_archiva_sus_lineas(self):
        self.tela_b.action_archive()
        self.assertFalse(self.doble_b.active)
        self.assertEqual(self.doble_b.archivado_por, 'referencia')
        self.assertTrue(self.doble.product_tmpl_id.active)  # sigue en la referencia de prueba
        self.tela_b.action_unarchive()
        self.assertTrue(self.doble_b.active)

    def test_ajuste_de_los_datos_existentes(self):
        self.solo.product_tmpl_id.with_context(safra_sync_activo=True).write({'active': False})
        self.assertTrue(self.solo.active)
        self.env['ir.config_parameter'].sudo().search(
            [('key', '=', 'website_quotes_safra.ajuste_activo_productos')]).unlink()
        self.env['safra.fabric.color']._ajuste_activo_productos()
        self.assertFalse(self.solo.active)
        self.assertEqual(self.solo.archivado_por, 'producto')

    def test_producto_eliminado_quita_su_linea(self):
        # 13-nov (Safra): eliminar el producto en Inventario quita su línea de la
        # referencia; si una cotización la usa, se archiva y la cotización la conserva.
        self.solo.product_tmpl_id.unlink()
        self.assertFalse(self.solo.exists())
        usada = self._color(self.tela, 'ZTUSADA', 'Usada Prueba')
        quote = self.env['safra.quote'].create({
            'partner_id': self.env.user.partner_id.id, 'user_id': self.env.user.id,
            'line_ids': [(0, 0, self.linea(color_id=usada.id))]})
        usada.product_tmpl_id.unlink()
        self.assertTrue(usada.exists())
        self.assertFalse(usada.active)
        self.assertEqual(usada.archivado_por, 'producto_eliminado')
        self.assertNotIn(usada, self.tela.color_ids)
        self.assertEqual(quote.line_ids.color_id, usada)

    def test_barrido_de_productos_ya_eliminados(self):
        # Las que quedaron sin producto antes de este ajuste conservan el código
        # del producto eliminado; las «Sin …» no tienen código y la que tiene el
        # código de un producto que existe tampoco se toca.
        Color = self.env['safra.fabric.color']
        huerfana = Color.create({'fabric_id': self.tela.id, 'code': 'ZT-ELIMINADO', 'name': 'Eliminado'})
        sin = Color.create({'fabric_id': self.tela.id, 'name': 'Sin control ZT'})
        sin.code = False
        sin_con_codigo = Color.create({'fabric_id': self.tela.id, 'code': 'ZT-SIN2', 'name': 'Sin cenefa ZT'})
        con_producto = Color.create({'fabric_id': self.tela.id, 'name': 'Solo ZT',
                                     'code': self.solo.product_tmpl_id._safra_quoter_code()})
        Color._ajuste_productos_eliminados()
        self.assertFalse(huerfana.active)
        self.assertEqual(huerfana.archivado_por, 'producto_eliminado')
        self.assertTrue(sin.active)
        self.assertTrue(sin_con_codigo.active)
        self.assertTrue(con_producto.active)

    def test_lineas_sin_producto_con_codigo_de_un_producto(self):
        Color = self.env['safra.fabric.color']
        codigo = lambda c: c.product_tmpl_id._safra_quoter_code()
        # Repetida: la referencia ya tiene la línea enlazada a ese producto.
        repetida = Color.create({'fabric_id': self.tela.id, 'name': 'Solo repetida', 'code': codigo(self.solo)})
        # Sin enlazar: el producto existe y la referencia no tiene su línea.
        otro = self._color(self.tela_b, 'ZTOTRO', 'Otro Prueba')
        suelta = Color.create({'fabric_id': self.tela.id, 'name': 'Otro suelta', 'code': codigo(otro)})
        # Sin enlazar con el producto archivado: se enlaza y queda archivada.
        viejo = self._color(self.tela_b, 'ZTVIEJO', 'Viejo Prueba')
        viejo.product_tmpl_id.action_archive()
        suelta_vieja = Color.create({'fabric_id': self.tela.id, 'name': 'Viejo suelta', 'code': codigo(viejo)})
        Color._ajuste_lineas_sin_producto()
        self.assertFalse(repetida.active)
        self.assertEqual(repetida.archivado_por, 'repetida')
        self.assertTrue(self.solo.active)
        self.assertEqual((suelta.product_tmpl_id, suelta.active), (otro.product_tmpl_id, True))
        self.assertEqual((suelta_vieja.product_tmpl_id, suelta_vieja.active, suelta_vieja.archivado_por),
                         (viejo.product_tmpl_id, False, 'producto'))
