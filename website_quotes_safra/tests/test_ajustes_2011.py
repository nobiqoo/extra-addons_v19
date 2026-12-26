# -*- coding: utf-8 -*-
"""Reunión 20-nov (primera entrega del sprint 2, hoja AJUSTES de la
plantilla de precios): los ajustes 4, 9, 10, 12, 14, 15 y 16."""
from datetime import date

from freezegun import freeze_time

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .test_precio_sprint2 import Sprint2Common


@tagged('post_install', '-at_install', 'safra')
class TestAjustes2011(Sprint2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Param.set_param('safra.descuento_modo', 'mayor')
        cls.motor = cls.variable('motor', 'unidad')
        cls.op_motor = cls.opcion(cls.enrollable, cls.motor, 'motor', 'MWIFI', 500000, descuento=17)

    def motor_de(self, calculo):
        return next(c['valor'] for c in calculo['conceptos'] if c['variable'] == 'motor')

    # --- Ajuste 4: el motor sin control, por opción: % o valor ------------
    def test_motor_sin_control_por_opcion(self):
        campo = self._campo('control')
        Mapping = self.env['safra.system.field'].with_context(active_test=False)
        if not Mapping.search_count([('system_id', '=', self.enrollable.id), ('field_id', '=', campo.id)]):
            Mapping.create({'system_id': self.enrollable.id, 'field_id': campo.id})
        otro = self.opcion(self.enrollable, self.motor, 'motor', 'MBAT', 400000)
        self.Param.set_param('safra.motor_sin_control_pct', '0')
        self.op_motor.write({'sin_control_tipo': 'pct', 'descuento_sin_control': 5})
        sin = {'width': 2, 'height': 2}
        noreq = self.control_no_requiero()
        # Hallazgo R-065: el 5 % va sobre el motor con su descuento: 500.000 − 17 % − 5 %.
        self.assertEqual(self.motor_de(self.calculo(attribute_values={'motor': 'MWIFI', 'control': noreq}, **sin)), 394250)
        self.assertIn('5 % sin control', ' '.join(c['calculo'] for c in self.calculo(
            attribute_values={'motor': 'MWIFI', 'control': noreq}, **sin)['conceptos']))
        # Solo el motor que lo tiene: el otro no baja.
        self.assertEqual(self.motor_de(self.calculo(attribute_values={'motor': 'MBAT', 'control': noreq}, **sin)), 400000)
        # Con control, no aplica.
        self.assertEqual(self.motor_de(self.calculo(attribute_values={'motor': 'MWIFI', 'control': 'CTRL'}, **sin)),
                         415000)
        # Como valor: se resta del precio del motor antes de su descuento.
        self.op_motor.write({'sin_control_tipo': 'valor', 'descuento_sin_control': 70000})
        calculo = self.calculo(attribute_values={'motor': 'MWIFI', 'control': noreq}, **sin)
        self.assertEqual(self.motor_de(calculo), 356900)                 # (500.000 − 70.000) − 17 %
        texto = next(c['calculo'] for c in calculo['conceptos'] if c['variable'] == 'motor')
        self.assertIn('− $ 70.000 sin control', texto)
        analisis = next(a for a in calculo['analisis'] if a['variable'] == 'motor')
        self.assertEqual((analisis['bruto'], analisis['neto']), (500000, 356900))
        self.assertEqual(self.motor_de(self.calculo(attribute_values={'motor': 'MWIFI', 'control': 'CTRL'}, **sin)),
                         415000)
        # Sin valor en la opción, el % de Ajustes (para todos los motores).
        self.Param.set_param('safra.motor_sin_control_pct', '3')
        self.assertEqual(self.motor_de(self.calculo(attribute_values={'motor': 'MBAT', 'control': noreq}, **sin)), 388000)
        # En la opción en 0 manda sobre Ajustes.
        otro.descuento_sin_control = 0
        self.assertEqual(self.motor_de(self.calculo(attribute_values={'motor': 'MBAT', 'control': noreq}, **sin)), 400000)

    # --- Ajuste 9: precio de la combinación de dos telas (2 en 1) ----------
    def test_combinacion_de_dos_telas(self):
        e = self.enrollable
        e.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        self.precio(e, self.tela_sheer, 91200)
        persiana = dict(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        # Sin combinación en la lista: cada tela con su precio (5 m² × 58.600 + 5 m² × 91.200).
        self.assertEqual(self.calculo(**persiana)['precio'], 749000)
        combinada = self.Base.create({'system_id': e.id, 'fabric_id': self.tela_sheer.id,
                                      'fabric2_id': self.tela.id, 'precio': 80000, 'vigencia': '112026'})
        self.assertIn('+ Tela Prueba', combinada.display_name)
        # Con combinación (en cualquier orden de las telas): toda el área a su precio.
        calculo = self.calculo(**persiana)
        self.assertEqual(calculo['precio'], 800000)
        self.assertIn('Sheer Prueba', calculo['conceptos'][0]['concepto'])
        self.assertIn('Tela Prueba', calculo['conceptos'][0]['concepto'])
        # Una sola tela sigue con su precio, no con el de la combinación.
        self.assertEqual(self.calculo(width=2.5, height=2)['precio'], 586000)
        # El color de la combinación manda sobre «todos los colores».
        self.Base.create({'system_id': e.id, 'fabric_id': self.tela_sheer.id, 'fabric2_id': self.tela.id,
                          'color2_id': self.blanco.id, 'precio': 85000, 'vigencia': '112026'})
        self.assertEqual(self.calculo(**persiana)['precio'], 850000)

    # --- Ajuste 10: la profundidad de onda sumada a la tela ----------------
    def test_profundidad_sumada_a_la_tela(self):
        e = self.enrollable
        filas = self.Base.search([('system_id', '=', e.id)])
        filas.write({'precio': 144700})
        for fila in filas:
            self.promo_mes(25, e, fila.fabric_id)
        self.opcion(e, self.variable('profundidad_onda', 'pct_base', 'recargo'), 'profundidad_onda_c', '2.8', 7)
        calculo = self.calculo(width=4, height=2, attribute_values={'profundidad_onda_c': '2.8'})
        # 8 m² × 144.700 = 1.157.600 + 7 % = 1.238.632; − 25 % = 928.974.
        self.assertNotIn('profundidad_onda_c', calculo['por_campo'])
        self.assertNotIn('profundidad_onda_c', calculo['campos_precio'])
        tela = calculo['por_campo']['fabric_id']
        self.assertEqual((round(tela['lista']), round(tela['valor'])), (1238632, 928974))
        self.assertEqual((calculo['tela_lista'], calculo['tela_neto']), (1238632, 928974))
        # El Precio Base del portal dice de dónde sale lo que sumó la profundidad.
        self.assertIn('+ Profundidad onda (2.8): 7 % de $ 1.157.600', calculo['detalle'])
        self.assertEqual(calculo['precio'], 928974)

    # --- Ajuste 12: dos abrazaderas con apertura Extremos ------------------
    def test_abrazadera_con_extremos(self):
        abrazadera = self.variable('abrazadera', 'unidad')
        abrazadera.formula_cantidad = False
        self.env['safra.system']._ajuste_abrazadera_extremos()
        self.assertEqual(abrazadera.formula_cantidad, "2 if apertura in ('3', 'extremos') else 1")
        line = self.Line.new(self.linea(width=2, height=2))
        for apertura, cantidad in (('3', 2), ('extremos', 2), ('1', 1), ('4', 1), ('libre', 1), ('', 1)):
            self.assertEqual(line._evaluar_precio(abrazadera.formula_cantidad, {'apertura': apertura}, 'abrazadera', []),
                             cantidad, apertura)
        # La que Safra ya cambió no se toca.
        abrazadera.formula_cantidad = '1'
        self.env['safra.system']._ajuste_abrazadera_extremos()
        self.assertEqual(abrazadera.formula_cantidad, '1')

    # --- Ajuste 14: Sheer Elegance en las reglas del corte de la tela ------
    def test_sheer_elegance_en_las_reglas_del_corte(self):
        from ..models import safra_reglas_17 as R17
        System = self.env['safra.system'].with_context(active_test=False)
        sheer = System.search([('code', '=', '02')], limit=1) or self._sistema(
            '02', 'SHEER ELEGANCE ZT', ['width', 'height', 'fabric_id', 'color_id'], (0.3, 3.5, 0.3, 4))
        antes = System.search([('code', 'in', list(R17.SISTEMAS_PERSIANA_ANTES))])
        Rule = self.env['safra.validation.rule'].with_context(active_test=False)
        regla = Rule.search([('code', '=', 'V_ANCHO_ROLLO')], limit=1)
        cambiada = Rule.search([('code', '=', 'V_ANADIDO')], limit=1)
        regla.system_ids = [(6, 0, antes.ids)]
        cambiada.system_ids = [(6, 0, antes[:1].ids)]           # Safra la cambió: no se toca
        Rule._ajuste_corte_sheer_elegance()
        self.assertIn(sheer, regla.system_ids)
        self.assertNotIn(sheer, cambiada.system_ids)
        self.assertIn('02', R17.SISTEMAS_PERSIANA)

    # --- Ajuste 15: sin vigencia del mes, la siguiente ---------------------
    # «Futura» depende de hoy: la prueba se fija en noviembre.
    @freeze_time('2026-11-15 12:00:00')
    def test_vigencia_siguiente(self):
        campo = self._campo('motor')
        general = self.Linea.create({'variable_id': self.motor.id, 'field_id': campo.id, 'opcion_valor': 'MGEN',
                                     'opcion': 'Motor general', 'valor': 300000, 'vigencia': '122026'})
        calculo = self.calculo(width=2, height=2, attribute_values={'motor': 'MGEN'})
        # Noviembre no tiene filas generales: rige la de diciembre.
        self.assertEqual(self.motor_de(calculo), 300000)
        self.Linea.create({'variable_id': self.motor.id, 'field_id': campo.id, 'opcion_valor': 'MGEN',
                           'opcion': 'Motor general', 'valor': 250000, 'vigencia': '102026'})
        self.assertEqual(self.motor_de(self.calculo(width=2, height=2, attribute_values={'motor': 'MGEN'})), 250000)
        self.assertEqual(general.with_context(sistema_actual=self.enrollable.id).en_sistema, 'futura')

    # --- Ajuste 16: lista de descuentos con un % por tela ------------------
    def test_descuento_por_tela(self):
        self.precio(self.enrollable, self.tela_sheer, 91200)
        nov = self.Descuento.create({'name': 'Promo nov telas', 'tipo': 'coleccion', 'porcentaje': 10,
                                     'traer_colores': False,
                                     'codigo_lista': '112026', 'system_ids': [(6, 0, self.enrollable.ids)],
                                     'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        nov.action_traer_telas()
        # 25-nov: una línea por fila de la lista base del sistema, con su sistema.
        filas = self.Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '!=', False),
                                  ('fabric2_id', '=', False)])
        self.assertEqual(set(nov.linea_ids.fabric_id.ids), set(filas.fabric_id.ids))
        self.assertEqual(nov.linea_ids.system_id, self.enrollable)
        self.assertEqual(set(nov.linea_ids.mapped('porcentaje')), {10})
        nov.linea_ids.filtered(lambda l: l.fabric_id == self.tela).porcentaje = 30
        nov.linea_ids.filtered(lambda l: l.fabric_id == self.tela_sheer).unlink()
        tela = self.calculo(width=2, height=2)
        self.assertEqual((tela['descuento'], tela['descuento_origen']), (30, 'de fin de colección (Promo nov telas)'))
        # Una tela que no está en la lista no lleva ese descuento.
        sheer = self.calculo(width=2, height=2, fabric_id=self.tela_sheer.id, color_id=self.sheer.id)
        self.assertEqual(sheer['descuento'], 0)
        # La línea del color manda sobre la de toda la tela.
        self.env['safra.precio.descuento.linea'].create({'descuento_id': nov.id, 'fabric_id': self.tela.id,
                                                          'color_id': self.blanco.id, 'porcentaje': 35})
        self.assertEqual(self.calculo(width=2, height=2)['descuento'], 35)
        # Importar la lista sin id actualiza la tela que ya está (y agrega la nueva).
        Linea = self.env['safra.precio.descuento.linea'].with_context(import_file=True)
        Linea.create([{'descuento_id': nov.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
                       'porcentaje': 40},
                      {'descuento_id': nov.id, 'fabric_id': self.tela_sheer.id, 'porcentaje': 12}])
        self.assertEqual(self.calculo(width=2, height=2)['descuento'], 40)
        self.assertEqual(self.calculo(width=2, height=2, fabric_id=self.tela_sheer.id,
                                      color_id=self.sheer.id)['descuento'], 12)
        self.assertEqual(len(nov.linea_ids.filtered(lambda l: l.fabric_id == self.tela)), 2)
        # Traer telas otra vez solo agrega las que faltan (la Sheer del sistema
        # que se borró) y no repite las que ya están.
        nov.action_traer_telas()
        antes = len(nov.linea_ids)
        nov.action_traer_telas()
        self.assertEqual(len(nov.linea_ids), antes)

    # --- 24-nov: lista de descuentos de accesorios, como el Excel de Safra --
    def test_descuento_por_accesorio(self):
        self.Param.set_param('safra.motor_sin_control_pct', '0')
        self.opcion(self.enrollable, self.motor, 'motor', 'MBAT', 400000, opcion='Motor batería')
        Opcion = self.env['safra.precio.opcion']
        mwifi = Opcion.search([('variable_id', '=', self.motor.id), ('valor', '=', 'MWIFI')])
        mbat = Opcion.search([('variable_id', '=', self.motor.id), ('valor', '=', 'MBAT')])
        nov = self.Descuento.create({'name': 'Promoción noviembre', 'tipo': 'mes', 'porcentaje': 20,
                                     'codigo_lista': '112026', 'aplica_a': 'accesorio',
                                     'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        # Traer accesorios: una línea por accesorio y opción de Variables por
        # sistema, sin sistema y sin duplicar (hallazgo R-063), con el % del descuento.
        nov.action_traer_accesorios()
        self.assertTrue(nov.accesorio_ids)
        self.assertFalse(nov.accesorio_ids.system_id)
        cuantas = len(nov.accesorio_ids)
        self.assertEqual(cuantas, len({(l.variable_id, l.opcion_id) for l in nov.accesorio_ids}))
        nov.action_traer_accesorios()
        self.assertEqual(len(nov.accesorio_ids), cuantas)
        del_motor = lambda opcion: nov.accesorio_ids.filtered(lambda l: l.opcion_id == opcion)
        self.assertTrue(del_motor(mwifi) and del_motor(mbat))
        self.assertEqual(set(nov.accesorio_ids.mapped('porcentaje')), {20})
        del_motor(mwifi).porcentaje = 30
        del_motor(mbat).unlink()
        motor = lambda valor: self.motor_de(self.calculo(width=2, height=2, attribute_values={'motor': valor}))
        self.assertEqual(motor('MWIFI'), 350000)
        # Una opción que no está en la lista no lleva ese descuento.
        self.assertEqual(motor('MBAT'), 400000)
        # Una línea sin sistema vale en todos; la del sistema manda sobre ella.
        Acc = self.env['safra.precio.descuento.accesorio']
        Acc.create([{'descuento_id': nov.id, 'variable_id': self.motor.id, 'opcion_id': mbat.id, 'porcentaje': 10},
                    {'descuento_id': nov.id, 'system_id': self.enrollable.id, 'variable_id': self.motor.id,
                     'opcion_id': mwifi.id, 'porcentaje': 45}])
        self.assertEqual(motor('MBAT'), 360000)
        self.assertEqual(motor('MWIFI'), 275000)
        # Importar: la opción como se exportó, «Nombre (código)»; sin id
        # actualiza la que ya está y agrega la nueva.
        self.assertEqual(Opcion.name_search('Motor batería (MBAT)', operator='=')[0][0], mbat.id)
        Acc.with_context(import_file=True).create([
            {'descuento_id': nov.id, 'system_id': self.enrollable.id, 'variable_id': self.motor.id,
             'opcion_id': mwifi.id, 'porcentaje': 25},
            {'descuento_id': nov.id, 'system_id': self.enrollable.id, 'opcion_id': mbat.id, 'porcentaje': 5}])
        self.assertEqual(motor('MWIFI'), 375000)
        self.assertEqual(motor('MBAT'), 380000)
        # Traer accesorios otra vez no repite los que ya están.
        antes = len(nov.accesorio_ids)
        nov.action_traer_accesorios()
        self.assertEqual(len(nov.accesorio_ids), antes)
        # Una opción de otro accesorio no se acepta.
        otra = self.variable('cenefa_prueba', 'unidad')
        with self.assertRaises(ValidationError):
            Acc.create({'descuento_id': nov.id, 'variable_id': otra.id, 'opcion_id': mbat.id, 'porcentaje': 5})

    # --- 25-nov: la promoción del mes con su lista de telas ---------------
    def test_promocion_del_mes_con_lista_de_telas(self):
        promo = self.promo_mes(20)
        calculo = self.calculo(width=2, height=2)
        self.assertEqual((calculo['descuento'], calculo['descuento_origen']), (20, 'del mes (Promoción nov)'))
        # Con otra promoción del mes general se aplica el mayor (como antes con
        # la columna de la lista base).
        self.Descuento.create({'name': 'Promo 25', 'tipo': 'mes', 'porcentaje': 25,
                               'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        self.assertEqual(self.calculo(width=2, height=2)['descuento_origen'], 'del mes (Promo 25)')
        self.promo_mes(30)
        self.assertEqual(self.calculo(width=2, height=2)['descuento'], 30)
        # La línea del color manda sobre la de toda la tela.
        self.promo_mes(40, color=self.blanco)
        self.assertEqual(self.calculo(width=2, height=2)['descuento'], 40)
        # Una línea de otro sistema no aplica en este.
        promo.linea_ids.write({'system_id': self.panel.id})
        self.assertEqual(self.calculo(width=2, height=2)['descuento_origen'], 'del mes (Promo 25)')

    def test_promocion_del_mes_en_la_combinacion(self):
        e = self.enrollable
        e.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        self.precio(e, self.tela_sheer, 91200)
        self.Base.create({'system_id': e.id, 'fabric_id': self.tela_sheer.id, 'fabric2_id': self.tela.id,
                          'precio': 80000, 'vigencia': '112026'})
        self.Descuento.create({'name': 'Combo nov', 'tipo': 'mes', 'porcentaje': 15,
                               'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30),
                               'fabric_ids': [(6, 0, self.tela_sheer.ids)], 'fabric2_ids': [(6, 0, self.tela.ids)]})
        calculo = self.calculo(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        self.assertEqual((calculo['descuento'], calculo['descuento_origen']), (15, 'del mes (Combo nov)'))
        self.assertEqual(calculo['precio'], 680000)

    def test_lista_de_telas_con_combinada(self):
        """25-nov (Safra): la línea con «Combinada con» es de la persiana con
        las dos telas y manda sobre la de cada tela sola."""
        e = self.enrollable
        e.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        self.precio(e, self.tela_sheer, 91200)
        self.Base.create({'system_id': e.id, 'fabric_id': self.tela_sheer.id, 'fabric2_id': self.tela.id,
                          'precio': 80000, 'vigencia': '112026'})
        # Hallazgo R-076: la lista del mes de la base no puede regir junto a esta.
        self.Descuento.search([('tipo', '=', 'mes')]).active = False
        lista = self.Descuento.create({'name': 'Promo nov', 'tipo': 'mes', 'porcentaje': 0, 'traer_colores': False,
                                       'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        lista.action_traer_telas()
        combo = lista.linea_ids.filtered('fabric2_id')
        self.assertEqual([(l.system_id, l.fabric_id, l.fabric2_id) for l in combo], [(e, self.tela_sheer, self.tela)])
        combo.porcentaje = 25
        lista.linea_ids.filtered(lambda l: l.fabric_id == self.tela_sheer and not l.fabric2_id).porcentaje = 10
        lista.linea_ids.filtered(lambda l: l.fabric_id == self.tela and not l.fabric2_id).porcentaje = 5
        calculo = self.calculo(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        self.assertEqual((calculo['descuento'], calculo['descuento_origen']), (25, 'del mes (Promo nov)'))
        self.assertEqual(calculo['precio'], 600000)
        # Sin la segunda tela no es la combinación: la línea de la tela sola.
        self.assertEqual(self.calculo(width=2, height=2)['descuento'], 5)
        # La misma combinación no se repite en la lista; «Combinada con» no puede ser la misma tela.
        with self.assertRaises(ValidationError):
            combo.copy({'porcentaje': 30})
        with self.assertRaises(ValidationError):
            combo.fabric2_id = self.tela_sheer

    def test_traer_telas_en_la_promocion_del_mes(self):
        # Hallazgo R-076: la lista del mes de la base no puede regir junto a esta.
        self.Descuento.search([('tipo', '=', 'mes')]).active = False
        mes = self.Descuento.create({'name': 'Promo mes', 'tipo': 'mes', 'porcentaje': 10, 'traer_colores': False,
                                     'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        mes.action_traer_telas()
        claves = {(f.system_id, f.fabric_id, f.color_id, f.fabric2_id) for f in self.Base.search(
            [('fabric_id', '!=', False)])}
        self.assertEqual({(l.system_id, l.fabric_id, l.color_id, l.fabric2_id) for l in mes.linea_ids}, claves)
        # Con sistemas en el descuento, solo los de esos sistemas.
        solo = self.Descuento.create({'name': 'Solo Enrollable', 'tipo': 'mes', 'porcentaje': 10, 'traer_colores': False,
                                      'system_ids': [(6, 0, self.enrollable.ids)],
                                      'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        solo.action_traer_telas()
        self.assertEqual(solo.linea_ids.system_id, self.enrollable)
        with self.assertRaises(ValidationError):
            solo.linea_ids[:1].system_id = self.panel

    def test_promocion_de_la_lista_base_pasa_a_descuentos(self):
        """La columna «% promoción del mes» que ya tenía la base pasa a un
        Descuento de tipo Promoción del mes por vigencia. Ya no es un campo:
        la columna se simula como la tiene una base que no ha migrado."""
        fila = self.Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela.id)], limit=1)
        # La fila de una combinación 2 en 1 pasa a una línea con «Combinada con».
        combinada = self.Base.create({'system_id': self.enrollable.id, 'fabric_id': self.tela_sheer.id,
                                      'fabric2_id': self.tela.id, 'precio': 80000, 'vigencia': '112026'})
        self.env.flush_all()
        cr = self.env.cr
        cr.execute("ALTER TABLE safra_precio_base ADD COLUMN IF NOT EXISTS descuento numeric")
        cr.execute("UPDATE safra_precio_base SET descuento = NULL")
        cr.execute("UPDATE safra_precio_base SET descuento = 21 WHERE id = %s", [fila.id])
        cr.execute("UPDATE safra_precio_base SET descuento = 12 WHERE id = %s", [combinada.id])
        antes = self.Descuento.search([]).ids
        self.Descuento._promocion_mes_a_descuentos()
        promo = self.Descuento.search([('id', 'not in', antes)])
        self.assertEqual((promo.tipo, promo.fecha_inicio, promo.fecha_fin), ('mes', date(2026, 11, 1), date(2026, 11, 30)))
        self.assertEqual({(l.system_id, l.fabric_id, l.fabric2_id, l.porcentaje) for l in promo.linea_ids},
                         {(self.enrollable, self.tela, self.env['safra.fabric'], 21),
                          (self.enrollable, self.tela_sheer, self.tela, 12)})
        self.assertEqual(self.calculo(width=2, height=2)['descuento'], 21)
        plantilla = self.env.ref('website_quotes_safra.exportar_precio_base')
        self.assertNotIn('descuento', plantilla.export_fields.mapped('name'))

    def test_preparar_vigencia_sin_sistema(self):
        """25-nov (Safra): «Preparar vigencia» con todos los sistemas deja las
        variables de la vigencia nueva sin sistema, en 0; en el mes nuevo esa
        fila manda sobre la del sistema del mes anterior."""
        Linea = self.env['safra.precio.variable.linea']
        sistemas = self.enrollable | self.panel
        # Sin «Copiar los precios», todo en 0 (la primera lista de Safra).
        wizard = self.env['safra.precio.preparar'].create({
            'system_ids': [(6, 0, sistemas.ids)], 'vigencia': '122026', 'traer_telas': False,
            'copiar_anterior': False})
        self.assertTrue(wizard.variables_sin_sistema)
        wizard.action_preparar()
        dic = Linea.search([('vigencia', '=', '122026')])
        generales = dic.filtered(lambda l: not l.system_id)
        self.assertTrue(generales)
        self.assertEqual(set(generales.mapped('valor')), {0.0})
        claves = [l._clave_opcion() for l in generales]
        self.assertEqual(len(claves), len(set(claves)))
        # Con sistema solo quedan las variables propias de un sistema (recargo por tubo…).
        from ..models.safra_precio import VARIABLES_SISTEMA
        propias = {code for code, *_resto in VARIABLES_SISTEMA}
        self.assertFalse(dic.filtered(lambda l: l.system_id and l.variable_id.code not in propias))
        # Otra vez, con «Completar», no repite nada.
        self.env['safra.precio.preparar'].create({
            'system_ids': [(6, 0, sistemas.ids)], 'vigencia': '122026', 'traer_telas': False,
            'copiar_anterior': False, 'completar': True}).action_preparar()
        self.assertEqual(Linea.search_count([('vigencia', '=', '122026')]), len(dic))
        # En diciembre la fila sin sistema manda sobre la del sistema de noviembre; en noviembre, no.
        general = generales.filtered('field_id')[:1]
        general.valor = 7000
        nov = self.Linea.create({'system_id': self.enrollable.id, 'variable_id': general.variable_id.id,
                                 'field_id': general.field_id.id, 'opcion_valor': general.opcion_valor,
                                 'opcion': general.opcion, 'valor': 5000, 'vigencia': '112026'})
        if general.field_id in self.enrollable.mapping_ids.filtered('active').field_id:
            self.assertIn(general, Linea._vigentes(self.enrollable, date(2026, 12, 10)))
            self.assertNotIn(nov, Linea._vigentes(self.enrollable, date(2026, 12, 10)))
            self.assertIn(nov, Linea._vigentes(self.enrollable, date(2026, 11, 10)))
            self.assertNotIn(general, Linea._vigentes(self.enrollable, date(2026, 11, 10)))
        # Importar la plantilla sin id actualiza la fila que ya existe.
        Linea.with_context(import_file=True).create([{
            'system_id': False, 'vigencia': '122026', 'variable_id': general.variable_id.id,
            'field_id': general.field_id.id, 'opcion_valor': general.opcion_valor,
            'opcion': general.opcion, 'valor': 8000}])
        self.assertEqual(general.valor, 8000)
        self.assertEqual(Linea.search_count([('vigencia', '=', '122026')]), len(dic))

    def test_preparar_sin_sistema_copia_la_anterior(self):
        """26-nov (reunión del 25-nov): con «Copiar los precios», la vigencia
        nueva sin sistema trae el valor de la anterior (el más común entre los
        sistemas) y solo lo nuevo queda en 0."""
        Linea = self.env['safra.precio.variable.linea']
        sistemas = self.enrollable | self.panel
        self.env['safra.precio.preparar'].create({
            'system_ids': [(6, 0, sistemas.ids)], 'vigencia': '112026', 'traer_telas': False,
            'copiar_anterior': False, 'completar': True}).action_preparar()
        nov = Linea.search([('vigencia', '=', '112026'), ('system_id', '=', False), ('field_id', '!=', False)])
        if not nov:
            self.skipTest('Los sistemas de prueba no tienen opciones con campo.')
        con_valor = nov[0]
        con_valor.write({'valor': 12345, 'descuento': 10})
        self.env['safra.precio.preparar'].create({
            'system_ids': [(6, 0, sistemas.ids)], 'vigencia': '012027', 'traer_telas': False}).action_preparar()
        ene = Linea.search([('vigencia', '=', '012027'), ('system_id', '=', False)])
        copia = ene.filtered(lambda l: l._clave_opcion() == con_valor._clave_opcion())
        self.assertEqual((copia.valor, copia.descuento), (12345, 10))

    def test_plantilla_descuentos_por_tela_con_combinada(self):
        plantilla = self.env.ref('website_quotes_safra.exportar_descuento_linea')
        plantilla.export_fields = [(5, 0, 0)] + [(0, 0, {'name': n}) for n in (
            'descuento_id', 'system_id', 'fabric_id', 'color_id', 'porcentaje')]
        self.Descuento._descuento_linea_combinada()
        self.assertEqual(plantilla.export_fields.mapped('name'),
                         ['descuento_id', 'system_id', 'fabric_id', 'color_id', 'fabric2_id', 'porcentaje'])

    # --- Exhibición: el tope con el descuento del cliente elegido en el portal ---
    def test_tope_exhibicion_con_el_cliente_del_portal(self):
        self.env['safra.validation.rule']._por_clave(['V_EXHIBICION_DESCUENTO_MAX']).write({'active': True})
        self.Descuento.create({'name': 'Lista Cliente Sprint 2', 'tipo': 'cliente', 'porcentaje': 40,
                               'partner_ids': [(6, 0, self.cliente.ids)],
                               'fecha_inicio': date(2026, 1, 1), 'fecha_fin': date(2026, 12, 31)})
        lineas = [self.linea(exhibition=True, exhibicion_descuento=40)]
        codigos = lambda pedido: {i['code'] for i in self.Line._validate_order(lineas, cross=False, pedido=pedido)}
        # Sin cliente, la tela solo tiene el 21 % de la lista base: 61 % no pasa del tope.
        self.assertNotIn('V_EXHIBICION_DESCUENTO_MAX', codigos({}))
        # Con el cliente que eligió el asesor (40 %), la suma llega a 80 %.
        self.assertIn('V_EXHIBICION_DESCUENTO_MAX', codigos({'cliente_id': self.cliente.id}))

    # --- Reunión 20-nov: escuadras con mínimo de 2, una sola fórmula ---------
    def test_escuadras_minimo_desde_el_catalogo(self):
        from ..models.safra_precio_calculo import FORMULA_ESCUADRAS
        # Como lo dejó la carga inicial del sprint 2.
        escuadras = self.variable('escuadras', 'unidad', formula='redondear_mas(ancho / 0.65)')
        fila = self.opcion(self.enrollable, escuadras, 'escuadras', '7_5', 1100, opcion='7,5 cm',
                           formula_cantidad='redondear(ancho / 0.65)')
        propia = self.opcion(self.enrollable, escuadras, 'escuadras', '9', 3600, opcion='9 cm',
                             formula_cantidad='redondear(ancho / 0.5)')
        self.assertEqual((escuadras.formula_cantidad, fila.formula_cantidad),
                         ('redondear_mas(ancho / 0.65)', 'redondear(ancho / 0.65)'))
        self.env['safra.system']._ajuste_escuadras_minimo()
        self.assertEqual(escuadras.formula_cantidad, FORMULA_ESCUADRAS)
        # La de la carga inicial se quita (toma la del catálogo); la que escribió Safra, no.
        self.assertFalse(fila.formula_cantidad)
        self.assertEqual(propia.formula_cantidad, 'redondear(ancho / 0.5)')

        def escuadras_de(ancho):
            calculo = self.calculo(width=ancho, height=2, attribute_values={'escuadras': '7_5'})
            return next(c['valor'] for c in calculo['conceptos'] if c['variable'] == 'escuadras')
        self.assertEqual(escuadras_de(1.2), 2 * 1100)
        self.assertEqual(escuadras_de(1.5), 2 * 1100)
        self.assertEqual(escuadras_de(2), 4 * 1100)
        self.assertEqual(escuadras_de(4), 7 * 1100)
        # Si Safra cambia después la fórmula del catálogo, el ajuste no la vuelve a tocar.
        escuadras.formula_cantidad = 'redondear_mas(ancho / 0.6)'
        self.env['safra.system']._ajuste_escuadras_minimo()
        self.assertEqual(escuadras.formula_cantidad, 'redondear_mas(ancho / 0.6)')
