# -*- coding: utf-8 -*-
"""24-nov: hallazgos de las pruebas del portal (consolidado de Safra, 17 a 19
de noviembre) que ya estaban corregidos y volvieron a fallar."""
from odoo.tests import HttpCase, new_test_user, tagged

from ..models.fields_vacio import dato_sin_digitar
from .common import SafraCommon

CAMPOS_RIEL = ['width', 'quantity', 'location', 'has_motor', 'motor', 'mando_position']


@tagged('post_install', '-at_install', 'safra')
class TestHallazgosSprint1(SafraCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.riel = cls._sistema('ZTRA', 'PRUEBA RIEL ARMADO', CAMPOS_RIEL, (0.30, 6.00, 0.0, 0.0))
        cls.onda = cls._sistema('ZTON', 'PRUEBA SIN CON MOTOR', ['width', 'height', 'quantity', 'fabric_id',
                                                                 'color_id', 'motor'], (0.30, 6.00, 0.30, 5.00))

    # --- R-003/R-005/R-011/R-012/R-020: sistemas sin tela -------------------
    def test_sistema_sin_tela(self):
        self.riel.unidad_cobro = 'ml_ancho'
        self.assertTrue(self.riel._sin_tela())
        self.assertFalse(self.enrollable._sin_tela())
        # La persiana se guarda sin referencia, color ni alto.
        quote = self.env['safra.quote'].create({
            'partner_id': self.env.user.partner_id.id,
            'line_ids': [(0, 0, {'system_id': self.riel.id, 'width': 2.0, 'quantity': 1, 'sequence': 10})]})
        self.assertEqual(len(quote.line_ids), 1)
        self.assertFalse(quote.line_ids.fabric_id)
        # Con un precio del sistema sin tela en la lista base, se cobra.
        self.env['safra.precio.base'].create({'system_id': self.riel.id, 'precio': 50000, 'vigencia': '112026'})
        calculo = self.env['safra.precio.base'].calcular(self.riel, 2.0, 0.0, [], fecha=self._fecha())
        self.assertTrue(calculo['precio'] > 0)

    def _fecha(self):
        from datetime import date
        return date(2026, 11, 15)

    # --- R-004/R-013/R-018: Motor y «Con motor» ----------------------------
    def test_dependencia_de_un_campo_que_el_sistema_no_tiene(self):
        maps = self.env['safra.system.field'].search([('system_id', '=', self.onda.id)])
        motor = maps.filtered(lambda m: m.field_id.code == 'motor')
        linea = self.Line.new({'system_id': self.onda.id, 'width': 2, 'height': 2})
        # El sistema no tiene «Con motor»: el Motor se ve.
        self.assertTrue(linea._campo_visible(motor, maps))
        # En el Enrollable sí lo tiene: con «Con motor» en No, no se ve.
        maps_e = self.env['safra.system.field'].search([('system_id', '=', self.enrollable.id)])
        linea_e = self.Line.new({'system_id': self.enrollable.id, 'width': 2, 'height': 2, 'has_motor': False})
        self.assertFalse(linea_e._campo_visible(maps_e.filtered(lambda m: m.field_id.code == 'motor'), maps_e))

    def test_ajuste_motor_sin_dependencia(self):
        Map = self.env['safra.system.field']
        motor_e = Map.search([('system_id', '=', self.enrollable.id), ('field_id.code', '=', 'motor')])
        motor_o = Map.search([('system_id', '=', self.onda.id), ('field_id.code', '=', 'motor')])
        (motor_e | motor_o).write({'clear_depends': True})
        self.env['safra.system']._ajuste_motor_dependencia()
        # Con «Con motor» en el sistema vuelve a depender; sin él, no se toca.
        self.assertFalse(motor_e.clear_depends)
        self.assertTrue(motor_o.clear_depends)

    # --- R-015: la regla de lamas del sistema elegido en «¿Se usará para?» ---
    def test_regla_de_lamas_del_sistema_elegido(self):
        Rule = self.env['safra.lamas.rule']
        sub_a = self._sistema('ZTSA', 'PRUEBA SUB A', ['width'], (0.3, 6, 0.3, 4))
        sub_b = self._sistema('ZTSB', 'PRUEBA SUB B', ['width'], (0.3, 6, 0.3, 4))
        Rule.create({'system_ids': [(6, 0, (self.riel | sub_a).ids)], 'apertura': 'any', 'drive_type': 'any',
                     'aux': 0, 'divisor': 0.1, 'adicional': 0})
        Rule.create({'system_ids': [(6, 0, (self.riel | sub_b).ids)], 'apertura': 'any', 'drive_type': 'any',
                     'aux': 0, 'divisor': 0.2, 'adicional': 0})
        self.assertEqual(Rule.compute_max(self.riel, 2.0, 'derecha', campos={'uso': 'ZTSA'}), 20)
        self.assertEqual(Rule.compute_max(self.riel, 2.0, 'derecha', campos={'uso': 'ZTSB'}), 10)

    # --- R-007: dónde se digita el dato ------------------------------------
    def test_aviso_dice_donde_se_digita(self):
        producto = self.blanco.product_tmpl_id
        self.assertIn('Inventario › Productos › el producto › pestaña Parametrización',
                      dato_sin_digitar(producto, 'safra_u_ancho_min'))

    # --- R-043: corte de la cenefa con la tela elegida para la cenefa -------
    def test_tela_de_la_cenefa(self):
        linea = self.Line.new({'system_id': self.panel.id, 'width': 2, 'height': 2,
                               'fabric_id': self.tela.id, 'color_id': self.blanco.id,
                               'fabric_id_2': self.tela_sheer.id, 'color_id_2': self.sheer.id,
                               'attribute_values': {'cenefa_tela_panel': 'Sheer Prueba Sheer Blanco'}})
        self.assertEqual(linea._tela_de_la_cenefa(), (self.tela_sheer, self.sheer))
        sin = self.Line.new({'system_id': self.panel.id, 'width': 2, 'height': 2,
                             'fabric_id': self.tela.id, 'color_id': self.blanco.id})
        self.assertEqual(sin._tela_de_la_cenefa(), (self.tela, self.blanco))

    # --- R-027 a R-031: Referencias y el producto --------------------------
    def test_referencias_y_producto(self):
        Color = self.env['safra.fabric.color'].with_context(active_test=False)
        linea = self._color(self.tela, 'ZTH01', 'Hallazgo Uno')
        producto = linea.product_tmpl_id
        # R-027/R-028: archivar la línea no archiva el producto y la línea sigue en la referencia.
        linea.action_archive()
        self.assertTrue(producto.active)
        self.assertIn(linea, self.tela.linea_todas_ids)
        self.assertNotIn(linea, self.tela.color_ids)
        # R-028: por defecto el formulario muestra solo las activas; «Ver archivadas» no se guarda.
        self.assertFalse(self.tela.ver_archivadas)
        self.tela.ver_archivadas = True
        self.tela.invalidate_recordset(['ver_archivadas'])
        self.assertFalse(self.tela.ver_archivadas)
        # R-029: volver a asociar la referencia reactiva la línea.
        producto.write({'safra_u_referencia_ids': [(3, self.tela.id)]})
        self.assertTrue(linea.exists())
        producto.write({'safra_u_referencia_ids': [(4, self.tela.id)]})
        self.assertTrue(linea.active)
        # R-029/R-030: quitar la referencia del U_Referencia archiva la línea
        # (con su motivo y su configuración) y volver a ponerla la reactiva.
        linea.etiqueta = 'Etiqueta Hallazgo'
        producto.write({'safra_u_referencia_ids': [(3, self.tela.id)]})
        self.assertFalse(linea.active)
        self.assertEqual(linea.archivado_por, 'u_referencia')
        self.assertTrue(producto.active)
        producto.write({'safra_u_referencia_ids': [(4, self.tela.id)]})
        self.assertTrue(linea.active)
        self.assertFalse(linea.archivado_por)
        self.assertEqual(linea.etiqueta, 'Etiqueta Hallazgo')
        self.assertEqual(Color.search_count([('product_tmpl_id', '=', producto.id)]), 1)
        # R-030: desmarcar el atributo saca el producto de Referencias.
        # 25-nov: la línea se archiva (no se borra) y vuelve al marcarlo otra vez.
        producto.safra_is_color = False
        self.assertEqual(Color.search([('product_tmpl_id', '=', producto.id)]), linea)
        self.assertFalse(linea.active)
        self.assertEqual(linea.archivado_por, 'atributo')
        producto.safra_is_color = True
        self.assertTrue(linea.active)
        self.assertEqual(linea.etiqueta, 'Etiqueta Hallazgo')
        # R-031: borrar la última línea desmarca el atributo.
        otra = self._color(self.tela_pesada, 'ZTH02', 'Hallazgo Dos')
        otra.unlink()
        self.assertFalse(self.env['product.template'].search([('safra_code', '=', 'ZTH02')]).safra_is_color)


@tagged('post_install', '-at_install', 'safra')
class TestPortalHallazgosSprint1(HttpCase, SafraCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.riel = cls._sistema('ZTRB', 'PRUEBA RIEL ARMADO B', CAMPOS_RIEL, (0.30, 6.00, 0.0, 0.0))
        cls.usuario = new_test_user(cls.env, login='safra_hallazgos_prueba', groups='base.group_portal')
        # Un campo de Referencias con dos líneas de la misma etiqueta: una no sirve con la tela.
        cat = cls.env['safra.product.option'].create({'name': 'Perfil Hallazgo', 'type': 'ref_categoria'})
        cls.ref = cls.env['safra.fabric'].create({'code': 'ZT-PH', 'name': 'Perfil Hallazgo', 'category_id': cat.id})
        cls.l1 = cls._color(cls.ref, 'ZTPH1', 'Perfil Deluxe Uno')
        cls.l2 = cls._color(cls.ref, 'ZTPH2', 'Perfil Deluxe Dos')
        cls.l3 = cls._color(cls.ref, 'ZTPH3', 'Perfil Aaa')
        (cls.l1 | cls.l2).write({'etiqueta': 'Perfil Deluxe'})
        cls.l3.etiqueta = 'Perfil Aaa'
        cls.l1.tela_excluida_ids = cls.tela
        campo = cls.env['safra.field'].create({
            'code': 'zt_perfil_h', 'name': 'Perfil hallazgo', 'field_type': 'ref_categoria',
            'ref_category_id': cat.id, 'default_value': 'Perfil Deluxe',
            'section_id': cls.env['safra.field.section'].search([], limit=1).id})
        cls.env['safra.system.field'].create({'system_id': cls.enrollable.id, 'field_id': campo.id,
                                              'sequence': 500})

    def setUp(self):
        super().setUp()
        self.authenticate('safra_hallazgos_prueba', 'safra_hallazgos_prueba')

    def config(self, sistema):
        return self.make_jsonrpc_request('/cotizador/ajax/config', {'system_id': sistema.id})

    def test_seccion_propia_del_sistema(self):
        # R-014: la sección del campo en este sistema manda sobre la del catálogo.
        mapa = self.env['safra.system.field'].search([('system_id', '=', self.riel.id),
                                                      ('field_id.code', '=', 'mando_position')])
        otra = self.env['safra.field.section'].search([('id', '!=', mapa.field_id.section_id.id)], limit=1)
        mapa.section_override_id = otra
        self.env.flush_all()
        campos = {f['code']: f for f in self.config(self.riel)['fields']}
        self.assertEqual(campos['mando_position']['section_code'], otra.code)

    def test_sin_tela_y_dependencias(self):
        config = self.config(self.riel)
        self.assertTrue(config['sin_tela'])
        self.assertFalse(self.config(self.enrollable)['sin_tela'])
        campos = {f['code']: f for f in config['fields']}
        self.assertEqual(campos['motor']['depends']['field'], 'has_motor')

    def test_opciones_agrupadas_y_orden(self):
        campos = {f['code']: f for f in self.config(self.enrollable)['fields']}
        opciones = campos['zt_perfil_h']['options']
        deluxe = next(o for o in opciones if o['label'] == 'Perfil Deluxe')
        # R-036: una de sus líneas sirve con la tela: no se oculta con ella.
        self.assertEqual(deluxe['sin_telas'], [])
        # R-032/R-033: el orden de las líneas manda; a igual orden, alfabético.
        self.assertEqual([o['label'] for o in opciones], ['Perfil Aaa', 'Perfil Deluxe'])
        self.l3.sequence = 50
        self.env.flush_all()
        campos = {f['code']: f for f in self.config(self.enrollable)['fields']}
        self.assertEqual([o['label'] for o in campos['zt_perfil_h']['options']], ['Perfil Deluxe', 'Perfil Aaa'])
        # R-044: el valor por defecto llega como se escribió (el portal lo cruza con la etiqueta).
        self.assertEqual(campos['zt_perfil_h']['default'], 'Perfil Deluxe')
