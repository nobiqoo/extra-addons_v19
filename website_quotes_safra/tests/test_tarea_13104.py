# -*- coding: utf-8 -*-
"""Tarea 13104 (2.4 Validación final): el precio base del portal sin la fecha
de la lista, el % de descuento junto a la Referencia (no en los accesorios)
y la ayuda en gris administrada desde el Catálogo de campos."""
from datetime import date

from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from ..models.safra_field import AYUDA_INICIAL
from .common import SafraCommon
from .test_precio_sprint2 import Sprint2Common


@tagged('post_install', '-at_install', 'safra')
class TestPortal13104(HttpCase, Sprint2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        new_test_user(cls.env, login='safra_13104',
                      groups='base.group_portal,website_quotes_safra.group_safra_ver_detalle_precio')
        cenefa = cls.variable('cenefa', 'ml_ancho')
        cls.opcion(cls.enrollable, cenefa, 'cenefa_panel', 'PVCC', 25000, opcion='PVC Clásica')
        cls.env['safra.system.field'].create({'system_id': cls.enrollable.id,
                                              'field_id': cls._campo('cenefa_panel').id, 'sequence': 500})

    def _precio(self):
        hoy = self.env['safra.quote']._hoy_colombia()
        vigencia = '%02d%04d' % (hoy.month, hoy.year)
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        self.Linea.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        linea = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id,
                 'color_id_0': self.blanco.id, 'width_0': '4', 'height_0': '2', 'quantity_0': '1',
                 'cenefa_panel_0': 'PVCC'}
        return self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'width': 4, 'height': 2, 'linea': linea})

    def test_precio_base_sin_fecha_de_la_lista(self):
        self.authenticate('safra_13104', 'safra_13104')
        res = self._precio()
        self.assertIn('8,00 m² × $ 58.600', res['precio_detalle'])
        self.assertNotIn('lista', res['precio_detalle'])
        self.assertNotIn('desde', res['precio_detalle'])

    def test_porcentaje_en_la_referencia_y_no_en_accesorios(self):
        hoy = self.env['safra.quote']._hoy_colombia()
        promo = self.promo_mes(26)
        promo.write({'fecha_inicio': date(hoy.year, hoy.month, 1), 'fecha_fin': date(hoy.year, hoy.month, 28)})
        self.authenticate('safra_13104', 'safra_13104')
        res = self._precio()
        self.assertEqual(res['por_campo_pct'].get('fabric_id'), 26)
        self.assertIn('fabric_id', res['por_campo_lista'])
        # La cenefa no muestra % aunque lleve descuento: su variable no lo pide.
        self.assertNotIn('cenefa_panel', res['por_campo_pct'])

    def test_referencia_sin_descuento_sin_porcentaje(self):
        self.authenticate('safra_13104', 'safra_13104')
        res = self._precio()
        self.assertEqual(res['por_campo_pct'], {})


@tagged('post_install', '-at_install', 'safra')
class TestAyudaCatalogo(TransactionCase):

    def test_ayuda_pasa_al_catalogo_sin_pisar_la_propia(self):
        Field = self.env['safra.field'].with_context(active_test=False)
        canal = Field.search([('code', '=', 'control_channel')], limit=1)
        motor = Field.search([('code', '=', 'motor')], limit=1)
        self.assertTrue(canal and motor)
        canal.help_text = False
        motor.help_text = 'Ayuda de Safra'
        Field._ayuda_inicial()
        self.assertEqual(canal.help_text, AYUDA_INICIAL['control_channel'])
        self.assertEqual(motor.help_text, 'Ayuda de Safra')

    def test_portal_usa_solo_la_ayuda_del_catalogo(self):
        from ..controllers.main import SafraQuoterController
        self.assertFalse(hasattr(SafraQuoterController, 'FIELD_HELP'))


@tagged('post_install', '-at_install', 'safra')
class TestMandoSoloManual(SafraCommon):
    """Punto 4 (reunión 02-dic: «bastón y mando son manuales»): la opción
    puede tener una segunda condición; Bastón sigue dependiendo de la
    apertura y además solo va sin motor."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        apertura = cls._campo('apertura')
        cls.mapa = cls.env['safra.system.field'].create({
            'system_id': cls.panel.id, 'field_id': cls._campo('mando_position').id, 'sequence': 300,
            'option_ids': [
                (0, 0, {'value': '1', 'name': 'Derecho', 'depends_field_id': apertura.id, 'depends_value': '!5'}),
                (0, 0, {'value': '4', 'name': 'Bastón', 'depends_field_id': apertura.id, 'depends_value': '1,2'}),
                (0, 0, {'value': '3', 'name': 'Doble Mando', 'depends_field_id': apertura.id, 'depends_value': '3,4,5'}),
            ]})
        cls.env['safra.field']._mando_solo_manual()

    def _opcion(self, valor):
        return self.mapa.option_ids.filtered(lambda o: o.value == valor)

    def test_migracion_marca_solo_las_manuales(self):
        for valor in ('4', '3'):
            opcion = self._opcion(valor)
            self.assertEqual((opcion.depends2_field_id.code, opcion.depends2_value), ('has_motor', 'not-selected'))
            self.assertEqual(opcion.depends_field_id.code, 'apertura', 'conserva la condición de la apertura')
        self.assertFalse(self._opcion('1').depends2_field_id)

    def test_baston_con_motor_no_aplica(self):
        manual = self.linea_panel(6, '1', mando_position='4')
        self.assertNotIn('V_OPCION_DEPENDENCIA', self.codigos([manual], cross=False))
        con_motor = self.linea_panel(6, '1', mando_position='4', has_motor=True)
        issues = [i for i in self.validar([con_motor], cross=False) if i['code'] == 'V_OPCION_DEPENDENCIA']
        self.assertTrue(issues)
        # El portal lleva al campo de la opción (reunión 02-dic).
        self.assertEqual(issues[0]['campo'], 'mando_position')
        # La primera condición sigue: Bastón con la apertura Extremos tampoco.
        extremos = self.linea_panel(6, '3', mando_position='4')
        self.assertIn('V_OPCION_DEPENDENCIA', self.codigos([extremos], cross=False))

    def test_regla_con_llevar_al_campo(self):
        """«Llevar al campo» de la regla manda sobre el campo del hallazgo."""
        regla = self.env['safra.validation.rule'].with_context(active_test=False).search(
            ['|', ('clave', '=', 'V_OPCION_DEPENDENCIA'), ('code', '=', 'V_OPCION_DEPENDENCIA')], limit=1)
        if not regla:
            self.skipTest('Sin la regla V_OPCION_DEPENDENCIA en Validaciones')
        regla.write({'active': True, 'campo_error_id': self._campo('apertura').id})
        con_motor = self.linea_panel(6, '1', mando_position='4', has_motor=True)
        issues = [i for i in self.validar([con_motor], cross=False) if i['code'] == 'V_OPCION_DEPENDENCIA']
        self.assertEqual(issues[0]['campo'], 'apertura')


@tagged('post_install', '-at_install', 'safra')
class TestAyudaCadenaExtra(TransactionCase):

    def test_ayuda_sin_cero(self):
        """Reunión 02-dic: si no requiere cadena extra se deja vacío, no 0."""
        self.assertNotIn('Cero', AYUDA_INICIAL['extra_chain'])
        self.assertIn('vacío', AYUDA_INICIAL['extra_chain'])
