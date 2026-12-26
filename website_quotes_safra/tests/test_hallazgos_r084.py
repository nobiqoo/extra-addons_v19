# -*- coding: utf-8 -*-
"""Hallazgos del consolidado de Safra (04-dic): R-084 (el riel armado se
cobra por su Tipo de Riel) y R-085 (el motor de la segunda persiana dice
por qué baja; $30.000 por cada soporte dependiente de la secuencia)."""
from odoo.tests import HttpCase, new_test_user, tagged

from .test_precio_sprint2 import Sprint2Common


@tagged('post_install', '-at_install', 'safra')
class TestHallazgosR084(Sprint2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.riel = cls._sistema('ZTRA', 'PRUEBA RIEL ARMADO', ['width', 'height', 'quantity', 'riel_tipo'],
                                (0.3, 6, 0.3, 4))
        cls.riel.write({'unidad_cobro': 'ml_ancho'})

    # --- R-084: sin campo Referencia ni lista base, cobra sus opciones
    def test_sistema_sin_referencia_cobra_sus_opciones(self):
        res = self.calcular(self.riel, 2.67, 2.26, [])
        self.assertTrue(res.get('sin_tela'))
        self.assertFalse(res['faltan'])
        variable = self.variable('riel', 'ml_ancho')
        self.opcion(self.riel, variable, 'riel_tipo', 'R6', 97700, opcion='Riel 6 Vías')
        calculo = self.calculo(system_id=self.riel.id, fabric_id=False, color_id=False, width=2.67, height=2.26,
                               attribute_values={'riel_tipo': 'R6'})
        self.assertEqual(calculo['precio'], round(2.67 * 97700))
        # Con lista base propia sigue cobrando la lista.
        self.precio(self.riel, None, 50000)
        self.assertFalse(self.calcular(self.riel, 2, 2, []).get('sin_tela'))
        # El sistema con Referencia sin precio sigue avisando.
        self.assertTrue(self.calcular(self.panel, 2, 2, [(self.tela, self.blanco)])['faltan'])

    def test_actualizada_al_abrir_sigue_marcando_lo_que_cambio(self):
        """La cotización guardada en $ 0 se actualiza sola al abrirla (R-070);
        al editarla, el riel sigue marcado contra lo que guardó el cliente."""
        variable = self.variable('riel', 'ml_ancho')
        quote = self.env['safra.quote'].create({'partner_id': self.cliente.id, 'line_ids': [(0, 0, {
            'system_id': self.riel.id, 'width': 2.0, 'height': 2.0, 'quantity': 1, 'location': 'Sala',
            'attribute_values': {'riel_tipo': 'R4'}})]})
        line = quote.line_ids
        line._guardar_precio_base()
        self.assertEqual(line.price_unit, 0)
        hoy = quote._hoy_colombia()
        self.opcion(self.riel, variable, 'riel_tipo', 'R4', 81800, opcion='Riel 4 Vías',
                    vigencia='%02d%04d' % (hoy.month, hoy.year))
        cambios = quote._actualizar_precios_portal()
        self.assertEqual([(c['antes'], c['ahora']) for c in cambios], [(0, 163600)])
        self.assertEqual(line.price_unit, 163600)
        calculo = line.with_context(safra_fecha_precio=hoy)._precio_calculo()
        antes = line._cambios_desde_guardado(calculo)
        self.assertEqual(antes['por_campo'], {'riel_tipo': 0})
        self.assertEqual(antes['precio'], 0)
        # Al abrirla otra vez no cambia nada y lo guardado por el cliente se conserva.
        self.assertFalse(quote._actualizar_precios_portal())
        self.assertEqual(line._cambios_desde_guardado(calculo)['precio'], 0)

    # --- R-085: el motor dice por qué baja en la persiana alineada
    def test_motor_alineado_lleva_su_nota(self):
        motor = self.variable('motor', 'unidad')
        self.opcion(self.enrollable, motor, 'motor', 'MWIFI', 500000, opcion='Motor Wifi', descuento=17)
        self.Param.set_param('safra.motor_alineado_pct', '20')
        persiana = dict(self.linea(width=2, height=2, has_motor=True, motor='MWIFI', aligned=True),
                        attribute_values={'motor': 'MWIFI'})
        quote = self.cotizacion([persiana, persiana])
        uno, dos = [l._precio_calculo() for l in quote.line_ids]
        self.assertFalse(uno['por_campo']['motor']['nota'])
        self.assertEqual(dos['por_campo']['motor']['nota'], 'Incluye 20 % por persiana alineada')

    # --- R-085: $30.000 por soporte dependiente
    def test_variables_de_soportes(self):
        def ctx(**vals):
            return self.Line.new(self.linea(**vals))._contexto_reglas(1, [], {})
        sin = ctx()
        self.assertEqual((sin['soporte_izq'], sin['soporte_der'], sin['soportes_dependientes']), ('', '', 0))
        izq = ctx(same_header=True, sequence_name='S1', soporte_izq='MANDO', soporte_der='DEP')
        der = ctx(same_header=True, sequence_name='S1', soporte_izq='DEP', soporte_der='TERMINAL')
        self.assertEqual((izq['soporte_der'], izq['soportes_dependientes']), ('DEP', 1))
        self.assertEqual((der['soporte_izq'], der['soportes_dependientes']), ('DEP', 0))
        # Sin Mismo cabezal no hay soportes.
        self.assertEqual(ctx(soporte_der='DEP')['soportes_dependientes'], 0)

    def test_ajuste_crea_el_cobro_una_vez(self):
        Variable = self.env['safra.precio.variable'].with_context(active_test=False)
        System = self.env['safra.system']
        variable = Variable.search([('code', '=', 'soporte_dependiente')])
        self.Linea.search([('variable_id', 'in', variable.ids)]).unlink()
        variable.unlink()
        System._ajuste_soporte_dependiente()
        variable = Variable.search([('code', '=', 'soporte_dependiente')])
        self.assertEqual((variable.forma_cobro, variable.formula_cantidad), ('unidad', 'soportes_dependientes'))
        fila = self.Linea.search([('variable_id', '=', variable.id)])
        self.assertEqual(len(fila), 1)
        self.assertFalse(fila.system_id)
        # Va con el campo Mismo cabezal: solo la ven los sistemas que lo tienen.
        self.assertEqual((fila.field_id.code, fila.opcion_valor), ('same_header', '1'))
        self.assertIn(fila, self.Linea._vigentes(self.enrollable, fila.fecha_desde))
        self.assertNotIn(fila, self.Linea._vigentes(self.panel, fila.fecha_desde))
        self.assertEqual((fila.valor, fila.condicion), (30000, 'soportes_dependientes > 0'))
        # Lo que cambie Safra se respeta.
        fila.valor = 32000
        System._ajuste_soporte_dependiente()
        self.assertEqual(self.Linea.search([('variable_id', '=', variable.id)]).valor, 32000)

    def test_cobra_cada_soporte_dependiente(self):
        variable = self.variable('soporte_dependiente', 'unidad', formula='soportes_dependientes')
        self.Linea.search([('variable_id', '=', variable.id)]).unlink()
        self.opcion(self.enrollable, variable, 'same_header', '1', 30000, opcion='Sí',
                    condicion='soportes_dependientes > 0')
        secuencia = {'same_header': True, 'sequence_name': 'S1'}
        quote = self.cotizacion([
            self.linea(soporte_izq='MANDO', soporte_der='DEP', **secuencia),
            self.linea(soporte_izq='DEP', soporte_der='DEP', **secuencia),
            self.linea(soporte_izq='DEP', soporte_der='TERMINAL', **secuencia)])

        def soporte(line):
            return sum(c['valor'] for c in line.precio_desglose if c['variable'] == 'soporte_dependiente')
        self.assertEqual([soporte(l) for l in quote.line_ids], [30000, 30000, 0])


@tagged('post_install', '-at_install', 'safra')
class TestHallazgosR084Portal(HttpCase, Sprint2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        new_test_user(cls.env, login='safra_r084', groups='base.group_portal')
        motor = cls.variable('motor', 'unidad')
        cls.opcion(cls.enrollable, motor, 'motor', 'MWIFI', 500000, opcion='Motor Wifi', descuento=17)
        cls.Param.set_param('safra.motor_alineado_pct', '20')

    def test_portal_manda_la_nota_del_motor(self):
        self.authenticate('safra_r084', 'safra_r084')
        hoy = self.env['safra.quote']._hoy_colombia()
        vigencia = '%02d%04d' % (hoy.month, hoy.year)
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        self.Linea.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        linea = {'system_id_0': self.enrollable.id, 'width_0': '2', 'height_0': '2', 'quantity_0': '1',
                 'location_0': 'Sala', 'aligned_0': 'on', 'has_motor_0': 'on', 'motor_0': 'MWIFI'}
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'width': 2, 'height': 2, 'linea': linea, 'previas': [dict(linea)]})
        self.assertEqual(res['por_campo_nota'], {'motor': 'Incluye 20 % por persiana alineada'})
