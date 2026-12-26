# -*- coding: utf-8 -*-
"""Hallazgos del consolidado de Safra (04 y 07-dic): R-088 (las validaciones
con condición «hallazgo» quedan con su condición escrita), R-089 (registro de
cambios de las validaciones) y R-090 (cobro mínimo en los sistemas que se
cobran por sus opciones). R-086 y R-087 están en test_revision_tubo."""
from odoo.tests import tagged

from .common import SafraCommon
from .test_precio_sprint2 import Sprint2Common
from ..models.safra_reglas_r088 import CONDICIONES


@tagged('post_install', '-at_install', 'safra')
class TestCondicionesR088(SafraCommon):

    def setUp(self):
        super().setUp()
        self.Rule = self.env['safra.validation.rule'].with_context(active_test=False)

    def test_ninguna_regla_queda_con_hallazgo(self):
        reglas = self.Rule._por_clave(list(CONDICIONES))
        self.assertTrue(reglas)
        for regla in reglas:
            self.assertNotEqual((regla.condition_code or '').strip(), 'hallazgo', regla.code)
            self.assertNotIn('hallazgo', regla.condition_code or '', regla.code)

    def test_ajuste_respeta_lo_que_agrego_safra(self):
        canal = self.Rule._por_clave(['V_CANAL_REQUERIDO'])
        bolsillo = self.Rule._por_clave(['V_BOLSILLO_TELA'])
        secuencia = self.Rule._por_clave(['V_SECUENCIA_MIN'])
        canal.condition_code = "hallazgo and control not in ('0', 'sin')"
        bolsillo.write({'condition_code': 'hallazgo', 'message': False})
        secuencia.condition_code = 'len(secuencia_lineas) == 1'
        self.Rule._ajuste_condiciones_r088()
        self.assertEqual(canal.condition_code, "(%s) and (control not in ('0', 'sin'))"
                         % CONDICIONES['V_CANAL_REQUERIDO'][0])
        self.assertEqual((bolsillo.condition_code, bolsillo.message), CONDICIONES['V_BOLSILLO_TELA'][:2])
        self.assertEqual(secuencia.condition_code, 'len(secuencia_lineas) == 1')

    def test_condicion_cambia_la_validacion(self):
        """La condición escrita manda: con el nombre de la secuencia vacío
        sale E20015; si Safra le agrega una condición, deja de salir."""
        lineas = [self.linea(same_header=True, sequence_name='', soporte_izq='MANDO',
                             soporte_der='TERMINAL')]
        self.assertTrue(self.mensajes(lineas, 'V_SECUENCIA_NOMBRE'))
        regla = self.Rule._por_clave(['V_SECUENCIA_NOMBRE'])
        regla.condition_code = regla.condition_code + ' and ancho > 5'
        self.assertFalse(self.mensajes(lineas, 'V_SECUENCIA_NOMBRE'))

    def test_secuencia_de_tres_con_dos_mandos(self):
        lineas = [self.linea(same_header=True, sequence_name='S1', soporte_izq=izq, soporte_der=der)
                  for izq, der in (('MANDO', 'DEP'), ('DEP', 'DEP'), ('DEP', 'MANDO'))]
        avisos = self.mensajes(lineas, 'V_SECUENCIA')
        self.assertEqual(len(avisos), 1)
        self.assertIn('Conflicto de tracción: persiana 1, persiana 2, persiana 3', avisos[0]['message'])
        # Bien armada no hay aviso.
        lineas[2]['soporte_der'] = 'TERMINAL'
        self.assertFalse(self.mensajes(lineas, 'V_SECUENCIA'))

    def test_express_con_el_tope_de_ajustes(self):
        self.env['ir.config_parameter'].sudo().set_param('safra.express_max_unidades', '3')
        lineas = [self.linea(quantity=2), self.linea(quantity=2)]
        avisos = [i for i in self.Line._validate_order(lineas, pedido={'safra_express': True})
                  if i['code'] == 'V_EXPRESS_CANTIDAD']
        self.assertEqual([(a['line'], a['message']) for a in avisos], [(
            0, 'E20041: Safra Express no se puede pedir en pedidos de más de 3 unidades; el '
               'pedido tiene 4. [V_EXPRESS_CANTIDAD]')])

    # --- R-089: registro de cambios ---------------------------------------
    def test_registro_de_cambios(self):
        # SafraCommon apaga el registro de cambios; aquí se prueba.
        regla = self.Rule._por_clave(['V_BOLSILLO_TELA']).with_context(tracking_disable=False)
        antes = len(regla.message_ids)
        regla.write({'condition_code': 'linea.bolsillo_size and tela and not tela.permite_bolsillo '
                                       'and ancho > 1', 'severity': 'warning'})
        self.env.flush_all()
        self.env.cr.precommit.run()
        mensajes = regla.message_ids
        self.assertGreater(len(mensajes), antes)
        cambios = mensajes[0].tracking_value_ids.mapped('field_id.name')
        self.assertIn('condition_code', cambios)
        self.assertIn('severity', cambios)


@tagged('post_install', '-at_install', 'safra')
class TestCobroMinimoR090(Sprint2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cenefa = cls._sistema('ZTCP', 'PRUEBA CENEFA PVC', ['width', 'quantity', 'riel_tipo'],
                                  (0.3, 6, 0, 0))
        cls.cenefa.write({'unidad_cobro': 'ml_ancho', 'cobro_minimo_tipo': 'largo', 'cobro_minimo': 2.0})

    def test_cobro_minimo_en_sus_opciones(self):
        variable = self.variable('riel', 'ml_ancho')
        self.opcion(self.cenefa, variable, 'riel_tipo', 'CPVC', 30000, opcion='Cenefa PVC')
        calculo = self.calculo(system_id=self.cenefa.id, fabric_id=False, color_id=False,
                               width=0.9, height=0, attribute_values={'riel_tipo': 'CPVC'})
        self.assertEqual(calculo['precio'], 60000)
        calculo = self.calculo(system_id=self.cenefa.id, fabric_id=False, color_id=False,
                               width=3.0, height=0, attribute_values={'riel_tipo': 'CPVC'})
        self.assertEqual(calculo['precio'], 90000)
        # Un sistema que se cobra por la tela no cambia: la opción va por su ancho.
        self.opcion(self.enrollable, variable, 'riel_tipo', 'CPVC', 30000, opcion='Cenefa PVC')
        self.enrollable.write({'cobro_minimo_tipo': 'area', 'cobro_minimo': 2.0})
        calculo = self.calculo(width=0.9, height=1.0, attribute_values={'riel_tipo': 'CPVC'})
        self.assertEqual(self.conceptos(calculo).get('Riel (Cenefa PVC)'), 27000)
