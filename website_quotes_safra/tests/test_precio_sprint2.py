# -*- coding: utf-8 -*-
from datetime import date

from odoo import http
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from .test_precio_base import PrecioCommon
from ..models.safra_precio_calculo import redondear, redondear_mas


class Sprint2Common(PrecioCommon):
    """Sprint 2 de precios: variables, descuentos y desglose. Los casos son
    las filas de ejemplo de la plantilla de Safra (Plantilla_Listas_Precio_031126)
    y los «Listo cuando» de la guía de Laura."""

    FECHA = date(2026, 11, 15)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Linea = cls.env['safra.precio.variable.linea']
        cls.Descuento = cls.env['safra.precio.descuento']
        cls.cliente = cls.env['res.partner'].create({'name': 'Cliente Sprint 2'})
        cls.Param = cls.env['ir.config_parameter'].sudo()
        cls.Param.set_param('safra.descuento_modo', 'prioridad')
        cls.Param.set_param('safra.express_pct', '15')

    @classmethod
    def variable(cls, code, forma, tipo='adicional', formula=None):
        """La variable del catálogo (la de la base o una nueva), con la forma
        de cobro y la cantidad del sprint 2."""
        Variable = cls.env['safra.precio.variable'].with_context(active_test=False)
        var = Variable.search([('code', '=', code)], limit=1)
        vals = {'forma_cobro': forma, 'tipo': tipo, 'formula_cantidad': formula or False, 'active': True,
                'name': code.replace('_', ' ').capitalize()}
        if var:
            var.write(vals)
            return var
        return Variable.create(dict(vals, code=code))

    @classmethod
    def opcion(cls, system, variable, campo=None, valor_op=None, valor=0.0, vigencia='112026', **vals):
        return cls.Linea.create(dict({
            'system_id': system.id, 'variable_id': variable.id,
            'field_id': cls._campo(campo).id if campo else False,
            'opcion_valor': valor_op, 'opcion': vals.pop('opcion', valor_op), 'valor': valor,
            'vigencia': vigencia}, **vals))

    @classmethod
    def control_no_requiero(cls):
        """Hallazgo R-077: la opción de control «No Requiero Control», la que
        da el descuento del motor sin control. Devuelve su código."""
        campo = cls._campo('control')
        Color = cls.env['safra.fabric.color']
        if not Color.search_count([('code', '=', 'ZT-NOREQ')]):
            ref = cls.env['safra.fabric'].create({'code': 'ZT-CTL-NOREQ', 'name': 'Controles R-077',
                                                  'category_id': campo.ref_category_id.id})
            Color.create({'fabric_id': ref.id, 'code': 'ZT-NOREQ', 'name': 'No Requiero Control',
                          'con_descuento_sin_control': True})
        return 'ZT-NOREQ'

    def cotizacion(self, lineas, **vals):
        quote = self.env['safra.quote'].create(dict({
            'partner_id': self.cliente.id, 'date': self.FECHA,
            'line_ids': [(0, 0, l) for l in lineas]}, **vals))
        quote.line_ids._guardar_precio_base()
        return quote

    def calculo(self, **vals):
        quote = self.env['safra.quote'].create({'partner_id': self.cliente.id, 'date': self.FECHA})
        return self.Line.new(dict(self.linea(**vals), quote_id=quote.id))._precio_calculo()

    def conceptos(self, calculo):
        return {c['concepto']: round(c['valor'], 2) for c in calculo['conceptos']}


@tagged('post_install', '-at_install', 'safra')
class TestVariablesEnrollable(Sprint2Common):
    """Hoja ENROLLABLE, fila 3: 4 × 2 m en Blackout Pinpoint ($58.600) con la
    promoción del mes al 26,3 % da $1.341.438 (BA3)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        e = cls.enrollable
        cls.Descuento.create({'name': 'Promoción noviembre', 'tipo': 'mes', 'porcentaje': 26.3,
                              'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        perfil = cls.variable('perfil', 'm2_base', 'recargo')
        cls.opcion(e, perfil, 'perfil', 'EST', 0, opcion='Perfil Estandar')
        cls.opcion(e, perfil, 'perfil', 'LUJ', 3600, opcion='Perfil Lujo')
        cover = cls.variable('cover_light', 'ml_alto')
        cls.opcion(e, cover, 'cover_light_profile', 'CL1', 22000, opcion='1 Lateral', formula_cantidad='alto')
        cls.opcion(e, cover, 'cover_light_profile', 'CL2', 22000, opcion='2 Lateral', formula_cantidad='2 * alto')
        felpa = cls.variable('felpa', 'ml_alto', formula='2 * alto')
        cls.opcion(e, felpa, 'coverlight_felpa', 'FELPA', 3000, opcion='Si')
        motor = cls.variable('motor', 'unidad')
        cls.opcion(e, motor, 'motor', 'MWIFI', 500000, opcion='Motor Wifi 6-28', descuento=17)
        cls.opcion(e, motor, 'motor', 'MBAT', 670000, opcion='Motor Batería', descuento=27)
        accesorio = cls.variable('accesorio_motor', 'unidad')
        cls.opcion(e, accesorio, 'control', 'MONO', 0, opcion='Monocanal')
        cls.opcion(e, accesorio, 'control', 'MULTI', 59300, opcion='Multicanal')
        cenefa = cls.variable('cenefa', 'ml_ancho')
        cls.opcion(e, cenefa, 'cenefa_panel', 'PVCC', 25000, opcion='PVC Clásica')
        unif = cls.variable('unificacion', 'ml_ancho')
        # Una sola opción * (cualquier tubo); sin fórmula de saltos cobra un salto × ancho.
        cls.opcion(e, unif, 'unificacion_mando', '*', 10500, opcion='Por salto de tubo')
        estampado = cls.variable('estampado', 'm2')
        cls.opcion(e, estampado, 'design_print', '1', 36200, opcion='Sí', descuento=10)
        escuadras = cls.variable('escuadras', 'unidad', formula='redondear_mas(ancho / 0.65)')
        cls.opcion(e, escuadras, 'escuadras', '7_5', 1100, opcion='7,5 cm', formula_cantidad='redondear(ancho / 0.65)')
        bolsillo = cls.variable('bolsillo', 'm2_tela')
        cls.opcion(e, bolsillo, 'bolsillo_size', '5', 0, opcion='5 cm', formula_cantidad='2 * 0.05 * ancho')
        tubo = cls.variable('recargo_tubo', 'pct_persiana', 'recargo')
        cls.opcion(e, tubo, None, False, 15, opcion='Manual', condicion='not con_motor and ancho > 3')
        cls.opcion(e, tubo, None, False, 15, opcion='Motorizado', condicion='con_motor and ancho > 3.51')

    def completa(self, **vals):
        attrs = {'cover_light_profile': 'CL2', 'coverlight_felpa': 'FELPA', 'motor': 'MWIFI',
                 'control': 'MONO', 'cenefa_panel': 'PVCC', 'unificacion_mando': 'r16',
                 'design_print': True, 'escuadras': '7_5', 'bolsillo_size': '5', 'perfil': 'EST'}
        attrs.update(vals.pop('attrs', {}))
        return dict({'width': 4, 'height': 2, 'has_motor': True, 'attribute_values': attrs}, **vals)

    def test_como_el_excel(self):
        calculo = self.calculo(**self.completa())
        conceptos = self.conceptos(calculo)
        # Guía 2.2, «Listo cuando»: cenefa AG3, unificación AJ3, 6 escuadras AS3, tubo AZ3.
        self.assertEqual(conceptos['Cenefa (PVC Clásica)'], 100000)
        self.assertEqual(conceptos['Unificacion (Por salto de tubo)'], 42000)
        self.assertEqual(conceptos['Escuadras (7,5 cm)'], 6600)
        self.assertEqual(redondear(conceptos['Recargo tubo (Motorizado)']), 54417)
        # Guía 2.3: con la promoción al 26,3 % la persiana queda en $345.506 (O3).
        self.assertEqual(redondear(468800 + conceptos['Descuento del mes (Promoción noviembre)']), 345506)
        self.assertEqual(conceptos['Motor (Motor Wifi 6-28)'], 415000)
        self.assertEqual(conceptos['Cover light (2 Lateral)'], 88000)
        self.assertEqual(conceptos['Felpa'], 12000)
        self.assertEqual(conceptos['Estampado'], 260640)
        self.assertEqual(conceptos['Bolsillo (5 cm)'], 17275.28)
        # Guía 2.4: total de la hoja (BA3).
        self.assertEqual(calculo['precio'], 1341438)
        self.assertEqual(calculo['descuento'], 26.3)
        self.assertNotIn('Accesorio motor (Monocanal)', conceptos)  # en 0 no sale

    def test_valor_y_calculo_de_cada_campo(self):
        # 19-nov (Safra): junto a cada campo, su valor con descuento y el
        # cálculo; el encabezado es el de la tela (primer renglón del desglose).
        calculo = self.calculo(**self.completa(attrs={'perfil': 'LUJ'}))
        campos = calculo['por_campo']
        self.assertEqual(calculo['tela_lista'], 468800)
        self.assertEqual(calculo['tela_pct'], 26.3)
        self.assertEqual(calculo['tela_neto'], 345506)
        self.assertEqual(campos['fabric_id']['valor'], 345505.6)
        self.assertEqual(campos['fabric_id']['calculo'], '8,00 m² × $ 58.600 − 26,3 %')
        self.assertEqual(campos['fabric_id']['lista'], 468800)
        # El perfil se suma al precio de lista: lleva el descuento de la tela.
        self.assertEqual(campos['perfil']['valor'], round(8 * 3600 * (1 - 0.263), 2))
        self.assertTrue(campos['perfil']['calculo'].endswith('− 26,3 %'))
        # Los adicionales ya traen su descuento.
        self.assertEqual(campos['motor']['valor'], 415000)
        self.assertEqual(campos['motor']['calculo'], '$ 500.000 − 17 %')
        self.assertEqual(campos['cover_light_profile']['valor'], 88000)
        # Lo que no tiene campo (recargo por tubo) va en su propio renglón.
        self.assertNotIn('', campos)
        self.assertEqual([(c['concepto'], round(c['valor'])) for c in calculo['sin_campo']],
                         # 15 % de (persiana con perfil de lujo − 26,3 % + bolsillo).
                         [('Recargo tubo (Motorizado)', 57601)])

    def test_orden_del_desglose(self):
        grupos = [c['grupo'] for c in self.calculo(**self.completa())['conceptos']]
        self.assertEqual(grupos, sorted(grupos, key=['base', 'descuento', 'tela', 'recargo',
                                                     'adicional', 'express'].index))

    def test_perfil_suma_al_precio_de_lista(self):
        conceptos = self.conceptos(self.calculo(**self.completa(attrs={'perfil': 'LUJ'})))
        self.assertEqual(conceptos['Perfil (Perfil Lujo)'], 28800)  # 8 m² × 3.600
        # El descuento del mes va sobre la tela más el perfil (62.200 × 8 = 497.600).
        self.assertEqual(redondear(conceptos['Descuento del mes (Promoción noviembre)']), -130869)

    def test_condicion_del_recargo_por_tubo(self):
        # Manual hasta 3 m no lleva recargo; a 3,20 m sí.
        manual = dict(has_motor=False, attrs={'motor': False})
        self.assertNotIn('Recargo tubo (Manual)', self.conceptos(self.calculo(**self.completa(width=2.9, **manual))))
        self.assertIn('Recargo tubo (Manual)', self.conceptos(self.calculo(**self.completa(width=3.2, **manual))))
        # Motorizado: desde 3,51 m.
        self.assertNotIn('Recargo tubo (Motorizado)', self.conceptos(self.calculo(**self.completa(width=3.4))))

    def test_opcion_que_no_aplica(self):
        self.Linea.search([('system_id', '=', self.enrollable.id),
                           ('variable_id.code', '=', 'cenefa')]).aplica = False
        self.assertNotIn('Cenefa (PVC Clásica)', self.conceptos(self.calculo(**self.completa())))

    def test_formula_mal_escrita(self):
        with self.assertRaises(ValidationError):
            self.Linea.search([('variable_id.code', '=', 'felpa'), ('system_id', '=', self.enrollable.id)]
                              ).condicion = 'ancho >'
        # Una variable que no existe se rechaza al guardar, como en Validaciones.
        felpa = self.Linea.search([('variable_id.code', '=', 'felpa'), ('system_id', '=', self.enrollable.id)])
        with self.assertRaisesRegex(ValidationError, 'No existe la variable «campo_que_no_existe»'), \
                self.env.cr.savepoint():
            felpa.condicion = 'campo_que_no_existe > 1'
        felpa.invalidate_recordset()
        # Un error que depende de los datos no rompe el precio: se avisa y la opción no se cobra.
        felpa.condicion = '1 / (ancho - ancho) > 0'
        calculo = self.calculo(**self.completa())
        self.assertNotIn('Felpa', self.conceptos(calculo))
        self.assertTrue(any('Felpa' in a for a in calculo['avisos']))

    def test_safra_express_y_guardado(self):
        quote = self.cotizacion([self.linea(**self.completa())], safra_express=True)
        line = quote.line_ids
        self.assertEqual(line.price_unit, redondear(1341438.012 * 1.15))
        self.assertEqual(line.descuento_pct, 26.3)
        self.assertIn('Promoción noviembre', line.descuento_origen)
        self.assertEqual(line.precio_lista, redondear((1341438.012 + 123294.4) * 1.15))
        self.assertIn('Safra Express', line.precio_desglose_html)
        self.assertEqual(line.precio_desglose[-1]['grupo'], 'express')

    def test_redondeos_de_excel(self):
        self.assertEqual((redondear(6.15), redondear(6.5), redondear(12.5)), (6, 7, 13))
        self.assertEqual((redondear_mas(6.15), redondear_mas(6.0)), (7, 6))


@tagged('post_install', '-at_install', 'safra')
class TestDescuentos(Sprint2Common):
    """Guía 2.3 y matriz, fila 49: un solo descuento; manda el del cliente,
    luego el del mes y luego el de la lista base (o el mayor, en Ajustes)."""

    def pct(self, **vals):
        calculo = self.calculo(width=4, height=2, **vals)
        return calculo['descuento'], calculo['descuento_origen']

    def test_prioridad(self):
        self.promo_mes(26.3)
        self.assertEqual(self.pct(), (26.3, 'del mes (Promoción nov)'))
        self.Descuento.create({'name': 'Portal', 'tipo': 'cliente', 'porcentaje': 14.5})
        self.assertEqual(self.pct(), (14.5, 'general (Portal)'))
        self.Descuento.create({'name': 'VIP', 'tipo': 'cliente', 'porcentaje': 10,
                               'partner_ids': [(6, 0, self.cliente.ids)]})
        self.assertEqual(self.pct(), (10, 'del cliente (VIP)'))
        # Con «el mayor», gana el del mes.
        self.Param.set_param('safra.descuento_modo', 'mayor')
        self.assertEqual(self.pct()[0], 26.3)

    def test_orden_de_los_descuentos(self):
        """Precios › Orden de los descuentos: con «Por prioridad» se aplica el
        primero que exista en el orden que deje Safra."""
        Orden = self.env['safra.precio.descuento.orden']
        self.assertEqual(Orden._orden(), ['cliente', 'general', 'mes', 'coleccion', 'lista_base'])
        self.Descuento.create({'name': 'Colección', 'tipo': 'coleccion', 'porcentaje': 5,
                               'fecha_inicio': date(2026, 11, 1)})
        self.Descuento.create({'name': 'Nov', 'tipo': 'mes', 'porcentaje': 26.3,
                               'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        self.Descuento.create({'name': 'Portal', 'tipo': 'cliente', 'porcentaje': 14.5})
        self.assertEqual(self.pct(), (14.5, 'general (Portal)'))
        # La promoción del mes pasa de primera.
        por_codigo = {o.code: o for o in Orden.search([])}
        por_codigo['mes'].sequence = 1
        self.assertEqual(self.pct(), (26.3, 'del mes (Nov)'))
        # El fin de colección antes que todas.
        por_codigo['coleccion'].sequence = 0
        self.assertEqual(self.pct(), (5, 'de fin de colección (Colección)'))
        # «El mayor de todos» no mira el orden.
        self.Param.set_param('safra.descuento_modo', 'mayor')
        self.assertEqual(self.pct()[0], 26.3)
        self.Param.set_param('safra.descuento_modo', 'prioridad')
        # Sin filas se usa el orden inicial; no se crean ni se borran desde la lista.
        Orden.search([]).unlink()
        self.assertEqual(self.pct(), (14.5, 'general (Portal)'))
        vista = Orden.get_view(self.env.ref('website_quotes_safra.view_safra_precio_descuento_orden_list').id, 'list')
        self.assertIn('create="0"', vista['arch'])
        # Aviso arriba de la lista: el orden solo aplica con «Por prioridad».
        self.assertIn('js_class="safra_lista_aviso"', vista['arch'])
        accion = self.env.ref('website_quotes_safra.action_safra_precio_descuento_orden')
        self.assertIn('Por prioridad', accion.context)
        self.assertTrue(self.env.ref('website_quotes_safra.menu_safra_precio_descuento_orden'))

    def test_fechas_sistemas_y_telas(self):
        self.Descuento.create({'name': 'Octubre', 'tipo': 'mes', 'porcentaje': 30,
                               'fecha_inicio': date(2026, 10, 1), 'fecha_fin': date(2026, 10, 31)})
        self.Descuento.create({'name': 'Solo panel', 'tipo': 'mes', 'porcentaje': 20,
                               'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30),
                               'system_ids': [(6, 0, self.panel.ids)]})
        self.Descuento.create({'name': 'Otra tela', 'tipo': 'mes', 'porcentaje': 25,
                               'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30),
                               'fabric_ids': [(6, 0, self.tela_sheer.ids)]})
        self.assertEqual(self.pct(), (0.0, ''))

    def test_cliente_de_la_empresa(self):
        empresa = self.env['res.partner'].create({'name': 'Empresa', 'is_company': True})
        self.cliente.parent_id = empresa
        self.Descuento.create({'name': 'Empresa', 'tipo': 'cliente', 'porcentaje': 12,
                               'partner_ids': [(6, 0, empresa.ids)]})
        self.assertEqual(self.pct()[0], 12)

    def test_promocion_sin_fechas(self):
        with self.assertRaises(ValidationError):
            self.Descuento.create({'name': 'Sin fechas', 'tipo': 'mes', 'porcentaje': 10})
        with self.assertRaises(ValidationError):
            self.Descuento.create({'name': 'Mucho', 'tipo': 'cliente', 'porcentaje': 120})


@tagged('post_install', '-at_install', 'safra')
class TestOtrosSistemas(Sprint2Common):
    """Los otros sistemas de prueba de la guía: Panel (varias telas), Cortina
    Onda Moderna (profundidad 2,8 y dobladillo) y Enrollable 2 en 1."""

    def test_panel_tela_mas_cara(self):
        # Hoja PANEL: 2 × 2 m, 4 telas (la más cara $118.000), perfil de lujo,
        # sin descuento del mes, motor −26,5 %, estampado y 4 escuadras de 15 cm = $1.148.834 (AL3).
        p = self.panel
        caras = self.env['safra.fabric'].create({'code': 'ZT-CARA', 'name': 'Tela Cara',
                                                 'system_ids': [(6, 0, p.ids)]})
        cara = self._color(caras, 'ZTCAR', 'Cara Blanco', ancho_rollo=3)
        self.precio(p, self.tela, 101200)
        self.precio(p, caras, 118000)
        self.opcion(p, self.variable('perfil', 'm2_base', 'recargo'), 'perfil', 'LUJ', 3600)
        self.opcion(p, self.variable('motor', 'unidad'), 'motor', 'MPANEL', 698500, descuento=26.5)
        self.opcion(p, self.variable('estampado', 'm2'), 'design_print', '1', 36200, descuento=10)
        self.opcion(p, self.variable('escuadras', 'unidad', formula='redondear_mas(ancho / 0.65)'),
                    'escuadras', '15', 4679)
        calculo = self.calculo(system_id=p.id, width=2, height=2, fabric_id=self.tela.id,
                               color_id=self.blanco.id, fabric_id_2=caras.id, color_id_2=cara.id,
                               attribute_values={'perfil': 'LUJ', 'motor': 'MPANEL', 'design_print': True,
                                                 'escuadras': '15'})
        conceptos = self.conceptos(calculo)
        self.assertIn('Tela Cara', calculo['conceptos'][0]['concepto'])
        self.assertEqual(conceptos['Escuadras (15)'], 18716)
        self.assertEqual(calculo['precio'], 1148834)

    def test_cortina_onda_moderna(self):
        # Hoja CORTINA ONDA MODERNA, fila 6: 4 × 2,9 m en Blackout LaMar ($144.700),
        # profundidad 2,8 (+7 %), descuento 25 %, bajo falso (+5 %), motor −26,5 %,
        # 7 escuadras de 15 cm, cenefa PVC moderna y abrazadera de 1,2 m = $2.105.513 (AK6).
        e = self.enrollable
        e.write({'cobro_minimo_tipo': 'alto', 'cobro_minimo': 2.2})
        filas = self.Base.search([('system_id', '=', e.id)])
        filas.write({'precio': 144700})
        for fila in filas:
            self.promo_mes(25, e, fila.fabric_id)
        self.opcion(e, self.variable('profundidad_onda', 'pct_base', 'recargo'), 'profundidad_onda_c', '2.8', 7)
        self.opcion(e, self.variable('dobladillo', 'pct_persiana', 'recargo'), 'bajofalso', 'BN_FALSO', 5)
        self.opcion(e, self.variable('motor', 'unidad'), 'motor', 'MCORT', 698500, descuento=26.5)
        self.opcion(e, self.variable('escuadras', 'unidad', formula='redondear_mas(ancho / 0.65)'),
                    'escuadras', '15', 4679)
        self.opcion(e, self.variable('cenefa', 'ml_ancho'), 'cenefa_panel', 'PVCM', 30000)
        self.opcion(e, self.variable('abrazadera', 'unidad'), 'abrazadera', 'A12', 25000)
        calculo = self.calculo(width=4, height=2.9, attribute_values={
            'profundidad_onda_c': '2.8', 'bajofalso': 'BN_FALSO', 'motor': 'MCORT', 'escuadras': '15',
            'cenefa_panel': 'PVCM', 'abrazadera': 'A12'})
        conceptos = self.conceptos(calculo)
        self.assertEqual(conceptos['Profundidad onda (2.8)'], 117496.4)
        self.assertAlmostEqual(conceptos['Dobladillo (BN_FALSO)'], 67350.62, delta=0.01)
        self.assertEqual(calculo['precio'], 2105513)

    def test_dos_en_uno_tela_mas_cara(self):
        # Guía 2.4: 2 × (2,5 × 2 m) = 10 m² × $91.200 (Sheer, la más cara) − 28,08 % = $655.910.
        e = self.enrollable
        e.write({'cobro_subsistemas': 2})
        self.precio(e, self.tela_sheer, 91200)
        self.Descuento.create({'name': 'Nov 2en1', 'tipo': 'mes', 'porcentaje': 28.08,
                               'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        calculo = self.calculo(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        self.assertEqual(calculo['precio'], 655910)
        self.assertIn('Sheer Prueba', calculo['conceptos'][0]['concepto'])
        # La tela del primer subsistema pasa a ser la más cara.
        self.Base.search([('system_id', '=', e.id), ('fabric_id', '=', self.tela.id)]).precio = 95000
        calculo = self.calculo(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        self.assertIn('Tela Prueba', calculo['conceptos'][0]['concepto'])

    def test_motor_ensamblado(self):
        e = self.enrollable
        self.opcion(e, self.variable('motor', 'unidad'), 'motor', 'MWIFI', 500000)
        self.opcion(e, self.variable('motor_ensamblado', 'pct_motor', 'recargo'), None, False, 15,
                    opcion='Motor + tubo')
        conceptos = self.conceptos(self.calculo(width=4, height=2, attribute_values={'motor': 'MWIFI'}))
        self.assertEqual(conceptos['Motor ensamblado (Motor + tubo)'], 75000)


@tagged('post_install', '-at_install', 'safra')
class TestExhibicion(Sprint2Common):
    """Matriz, fila 3 (guía 2.3): el asesor digita el descuento de exhibición
    (máximo 70 %) que necesita la aprobación de Gerencia comercial."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Param.set_param('safra.exhibicion.descuento_max', '70')
        cls.Param.set_param('safra.exhibicion.motor_adicional_max', '15')
        cls.Descuento.create({'name': 'Portal', 'tipo': 'cliente', 'porcentaje': 21})
        cls.opcion(cls.enrollable, cls.variable('motor', 'unidad'), 'motor', 'MWIFI', 500000, descuento=17)
        cls.gerente = new_test_user(cls.env, login='zt_gerente', groups='base.group_user,'
                                    'website_quotes_safra.group_safra_aprobacion_comercial')

    def test_descuento_de_exhibicion_se_suma_al_de_la_tela(self):
        # Reunión 13-nov: el de exhibición se suma al que ya tiene la tela.
        calculo = self.calculo(width=4, height=2, exhibition=True, exhibicion_descuento=39,
                               exhibicion_descuento_motor=10, attribute_values={'motor': 'MWIFI'})
        self.assertEqual((calculo['descuento'], calculo['descuento_origen']),
                         (60, 'general (Portal) + 39 % de exhibición'))
        self.assertEqual(self.conceptos(calculo)['Motor (MWIFI)'], 365000)  # 500.000 − 27 %
        # Sin la casilla Exhibición el descuento digitado no cuenta.
        self.assertEqual(self.calculo(width=4, height=2, exhibicion_descuento=60)['descuento'], 21)

    def test_topes(self):
        reglas = self.env['safra.validation.rule']._por_clave(
            ['V_EXHIBICION_DESCUENTO_MAX', 'V_EXHIBICION_MOTOR_MAX', 'V_EXHIBICION_APROBACION'])
        self.assertEqual(len(reglas), 3)
        reglas.write({'active': True})
        # Las pruebas dejan las reglas como error; esta nace como información.
        reglas.filtered(lambda r: r.code == 'V_EXHIBICION_APROBACION').severity = 'info'
        alto = self.codigos([self.linea(exhibition=True, exhibicion_descuento=75)], cross=False)
        self.assertIn('V_EXHIBICION_DESCUENTO_MAX', alto)
        # Con el 21 % que ya tiene la tela, hasta 49 % más (la suma llega a 70 %).
        self.assertIn('V_EXHIBICION_DESCUENTO_MAX', self.codigos(
            [self.linea(exhibition=True, exhibicion_descuento=50)], cross=False))
        bien = self.validar([self.linea(exhibition=True, exhibicion_descuento=49)], cross=False)
        self.assertNotIn('V_EXHIBICION_DESCUENTO_MAX', {i['code'] for i in bien})
        self.assertEqual([i['severity'] for i in bien if i['code'] == 'V_EXHIBICION_APROBACION'], ['info'])
        motor = self.codigos([self.linea(exhibition=True, exhibicion_descuento_motor=20)], cross=False)
        self.assertIn('V_EXHIBICION_MOTOR_MAX', motor)

    def test_aprobacion_comercial(self):
        quote = self.cotizacion([self.linea(width=4, height=2, exhibition=True, exhibicion_descuento=60)])
        quote._pedir_aprobacion_comercial()
        quote._update_design_state()
        self.assertEqual((quote.aprobacion_comercial, quote.state), ('pendiente', 'pending_commercial'))
        self.assertIn('60 %', quote.aprobacion_comercial_resumen)
        self.assertTrue(quote.activity_ids.filtered(lambda a: a.user_id == self.gerente))
        with self.assertRaises(UserError):
            quote.action_confirm()
        # Solo Gerencia comercial aprueba.
        with self.assertRaises(UserError):
            quote.with_user(new_test_user(self.env, login='zt_asesor', groups='base.group_user')
                            ).action_aprobar_comercial()
        quote.with_user(self.gerente).action_aprobar_comercial()
        self.assertEqual((quote.aprobacion_comercial, quote.state), ('aprobada', 'draft'))
        # Si el asesor cambia el descuento, se pide otra vez.
        quote.line_ids.exhibicion_descuento = 65
        quote._pedir_aprobacion_comercial()
        self.assertEqual(quote.aprobacion_comercial, 'pendiente')

    def test_rechazo(self):
        quote = self.cotizacion([self.linea(width=4, height=2, exhibition=True, exhibicion_descuento=60)])
        quote._pedir_aprobacion_comercial()
        quote._update_design_state()
        accion = quote.with_user(self.gerente).action_rechazar_comercial()
        asistente = self.env[accion['res_model']].with_user(self.gerente).create({
            'quote_id': quote.id, 'motivo': 'Máximo 50 %'})
        asistente.action_rechazar()
        self.assertEqual((quote.aprobacion_comercial, quote.state), ('rechazada', 'draft'))
        self.assertEqual(quote.aprobacion_comercial_motivo, 'Máximo 50 %')
        # El asesor lo ajusta y al guardar se pide de nuevo.
        quote.line_ids.exhibicion_descuento = 50
        quote._pedir_aprobacion_comercial()
        quote._update_design_state()
        self.assertEqual((quote.aprobacion_comercial, quote.state), ('pendiente', 'pending_commercial'))

    def test_informe_de_exhibiciones(self):
        """Matriz, fila 3 (Informes): Cotizador Safra › Persianas de
        exhibición lista solo esas persianas, con el descuento digitado y su
        aprobación."""
        quote = self.cotizacion([self.linea(width=4, height=2, exhibition=True, exhibicion_descuento=60),
                                 self.linea(width=3, height=2)])
        quote._pedir_aprobacion_comercial()
        accion = self.env.ref('website_quotes_safra.action_safra_quote_line_exhibicion')
        self.assertIn("'search_default_exhibicion': 1", accion.context)
        lineas = self.Line.search([('quote_id', '=', quote.id), ('exhibition', '=', True)])
        self.assertEqual(len(lineas), 1)
        self.assertEqual((lineas.exhibicion_descuento, lineas.aprobacion_comercial), (60, 'pendiente'))
        vista = self.Line.get_view(accion.view_id.id, 'list')['arch']
        for campo in ('exhibicion_descuento', 'exhibicion_descuento_motor', 'aprobacion_comercial'):
            self.assertIn('name="%s"' % campo, vista)


@tagged('post_install', '-at_install', 'safra')
class TestPrecioPortalSprint2(HttpCase, Sprint2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        new_test_user(cls.env, login='safra_precio2', groups='base.group_portal,website_quotes_safra.group_safra_ver_detalle_precio')
        cenefa = cls.variable('cenefa', 'ml_ancho')
        cls.opcion(cls.enrollable, cenefa, 'cenefa_panel', 'PVCC', 25000, opcion='PVC Clásica')
        # El portal solo lee los campos que el sistema tiene en el formulario.
        cls.env['safra.system.field'].create({'system_id': cls.enrollable.id,
                                              'field_id': cls._campo('cenefa_panel').id, 'sequence': 500})

    def test_ajax_precio_con_la_persiana(self):
        self.authenticate('safra_precio2', 'safra_precio2')
        hoy = self.env['safra.quote']._hoy_colombia()
        vigencia = '%02d%04d' % (hoy.month, hoy.year)
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        self.Linea.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        linea = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id,
                 'color_id_0': self.blanco.id, 'width_0': '4', 'height_0': '2', 'quantity_0': '1',
                 'cenefa_panel_0': 'PVCC', 'safra_express': 'on'}
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'width': 4, 'height': 2, 'linea': linea})
        # 468.800 + cenefa 4 ml × 25.000; Safra Express lo suma el portal aparte.
        self.assertEqual(res['price'], 568800)
        self.assertEqual([c['concepto'] for c in res['desglose']][1], 'Cenefa (PVC Clásica)')


    def test_precio_de_cada_campo(self):
        # 13-nov (Safra): como el portal actual, cada campo que cobra muestra su
        # valor, también para quien no ve el desglose.
        new_test_user(self.env, login='safra_sin_detalle2', groups='base.group_portal')
        self.authenticate('safra_sin_detalle2', 'safra_sin_detalle2')
        hoy = self.env['safra.quote']._hoy_colombia()
        vigencia = '%02d%04d' % (hoy.month, hoy.year)
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        self.Linea.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        linea = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id,
                 'color_id_0': self.blanco.id, 'width_0': '4', 'height_0': '2', 'quantity_0': '1',
                 'cenefa_panel_0': 'PVCC'}
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'width': 4, 'height': 2, 'linea': linea})
        self.assertEqual(res['por_campo']['cenefa_panel'], 100000)
        # 19-nov: la tela va en Referencia; el cálculo solo para el grupo.
        self.assertEqual(res['por_campo']['fabric_id'], res['tela_neto'])
        # La tela sin descuento no se tacha.
        self.assertEqual(res['por_campo_lista'], {})
        self.assertIn('cenefa_panel', res['campos_precio'])
        self.assertEqual(res['desglose'], [])
        # Sin cenefa el campo sigue en los que cobran (se ve en $ 0).
        linea.pop('cenefa_panel_0')
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'width': 4, 'height': 2, 'linea': linea})
        self.assertEqual(set(res['por_campo']), {'fabric_id'})
        self.assertIn('cenefa_panel', res['campos_precio'])

    def test_cotizacion_guardada_marca_lo_que_cambio(self):
        """20-nov (Safra): al editar una cotización guardada el precio es el de
        hoy, y el portal marca (en azul) los precios que no estaban o que
        cambiaron desde que se guardó, con lo que costaban entonces."""
        from odoo import http
        self.authenticate('safra_precio2', 'safra_precio2')
        hoy = self.env['safra.quote']._hoy_colombia()
        vigencia = '%02d%04d' % (hoy.month, hoy.year)
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        self.Linea.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        linea = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id,
                 'color_id_0': self.blanco.id, 'width_0': '4', 'height_0': '2', 'quantity_0': '1',
                 'location_0': 'Sala', 'cenefa_panel_0': 'PVCC'}
        datos = dict(linea, guardar_borrador='1', csrf_token=http.Request.csrf_token(self))
        self.url_open('/cotizador/submit', data=datos, allow_redirects=False)
        quote = self.env['safra.quote'].search([('user_id.login', '=', 'safra_precio2')], order='id desc', limit=1)
        guardada = quote.line_ids
        self.assertEqual(guardada.price_unit, 568800)               # 468.800 + cenefa 4 × 25.000
        self.assertEqual(guardada.precio_calculo['por_campo']['cenefa_panel']['valor'], 100000)

        def precio(**extra):
            return self.make_jsonrpc_request('/cotizador/ajax/precio', dict({
                'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
                'width': 4, 'height': 2, 'linea': linea, 'quote_id': quote.id,
                'linea_guardada': guardada.id}, **extra))

        # Sin cambios, nada marcado.
        res = precio()
        self.assertEqual((res['price'], res['por_campo_antes'], res['precio_antes']), (568800, {}, None))
        # Sube la cenefa y aparece un recargo: precio de hoy, con lo de antes.
        self.Linea.search([('system_id', '=', self.enrollable.id), ('opcion_valor', '=', 'PVCC')]).valor = 30000
        tubo = self.variable('recargo_tubo', 'pct_persiana', 'recargo')
        self.opcion(self.enrollable, tubo, None, False, 10, opcion='Manual', vigencia=vigencia)
        res = precio()
        self.assertEqual(res['price'], 588800 + 46880)              # cenefa 120.000 y 10 % de 468.800
        self.assertEqual(res['por_campo_antes'], {'cenefa_panel': 100000})
        self.assertEqual(res['sin_campo_antes'], {'Recargo tubo (Manual)': 0})
        self.assertEqual(res['precio_antes'], 568800)
        # Una persiana nueva (o de otra cotización) no marca nada.
        res = precio(linea_guardada=None)
        self.assertEqual((res['por_campo_antes'], res['precio_antes']), ({}, None))
        # Al guardar, queda el precio de hoy.
        self.url_open('/cotizador/submit', data=dict(datos, quote_id=str(quote.id)), allow_redirects=False)
        self.assertEqual(quote.line_ids.price_unit, 635680)

@tagged('post_install', '-at_install', 'safra')
class TestClienteDelAsesor(HttpCase, Sprint2Common):
    """Reunión 13-nov (Safra): no todos los clientes tienen usuario del portal.
    El asesor elige el cliente antes que nada; los precios y descuentos son
    los de ese cliente y la cotización queda a su nombre."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.asesor = new_test_user(cls.env, login='safra_asesor',
                                   groups='base.group_portal,website_quotes_safra.group_safra_elegir_cliente')
        cls.sin_grupo = new_test_user(cls.env, login='safra_sin_grupo', groups='base.group_portal')
        cls.empresa = cls.env['res.partner'].create({'name': 'Cliente Sin Usuario ZT', 'is_company': True,
                                                     'vat': '900111222'})
        cls.Descuento.create({'name': 'Lista ZT', 'tipo': 'cliente', 'porcentaje': 20,
                              'partner_ids': [(6, 0, cls.empresa.ids)]})

    def precio_portal(self, cliente_id):
        hoy = self.env['safra.quote']._hoy_colombia()
        vigencia = '%02d%04d' % (hoy.month, hoy.year)
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        self.Linea.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        linea = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id,
                 'color_id_0': self.blanco.id, 'width_0': '4', 'height_0': '2', 'quantity_0': '1'}
        return self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'width': 4, 'height': 2, 'linea': linea, 'cliente_id': cliente_id})

    def test_buscar_clientes(self):
        self.authenticate('safra_asesor', 'safra_asesor')
        res = self.make_jsonrpc_request('/cotizador/ajax/clientes', {'term': '900111'})
        self.assertEqual([c['id'] for c in res], self.empresa.ids)
        # Sin el grupo no se buscan clientes.
        self.authenticate('safra_sin_grupo', 'safra_sin_grupo')
        self.assertEqual(self.make_jsonrpc_request('/cotizador/ajax/clientes', {'term': '900111'}), [])

    def test_mismos_clientes_que_en_la_lista_del_cliente(self):
        """El selector del portal y «Clientes» de la lista del cliente
        ofrecen los mismos contactos."""
        contacto = self.env['res.partner'].create({'name': 'Contacto ZT Hijo', 'parent_id': self.empresa.id})
        interno = new_test_user(self.env, login='safra_interno_zt', name='Interno ZT', groups='base.group_user')
        portal = self.env['res.users'].search([('login', '=', 'safra_sin_grupo')])
        campo = self.Descuento._fields['partner_ids']
        en_descuento = self.env['res.partner'].search(list(campo.domain) + [('name', 'ilike', 'ZT')])
        self.authenticate('safra_asesor', 'safra_asesor')
        en_portal = self.make_jsonrpc_request('/cotizador/ajax/clientes', {'term': 'ZT'})
        self.assertEqual(sorted(c['id'] for c in en_portal), sorted(en_descuento.ids))
        self.assertIn(self.empresa, en_descuento)
        self.assertNotIn(contacto, en_descuento)
        self.assertNotIn(interno.partner_id, en_descuento)
        # Los usuarios del portal sí son clientes.
        portal.partner_id.name = 'Portal ZT'
        en_descuento = self.env['res.partner'].search(list(campo.domain) + [('name', 'ilike', 'ZT')])
        self.assertIn(portal.partner_id, en_descuento)

    def test_descuento_del_cliente_elegido(self):
        self.authenticate('safra_asesor', 'safra_asesor')
        self.assertEqual((self.precio_portal(self.empresa.id)['discount_pct'], self.precio_portal(False)['discount_pct']),
                         (20, 0))
        # Sin el grupo, el cliente que mande el portal no cuenta.
        self.authenticate('safra_sin_grupo', 'safra_sin_grupo')
        self.assertEqual(self.precio_portal(self.empresa.id)['discount_pct'], 0)

    def test_cotizacion_a_nombre_del_cliente(self):
        self.authenticate('safra_asesor', 'safra_asesor')
        datos = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id,
                 'color_id_0': self.blanco.id, 'width_0': '1.5', 'height_0': '1.8', 'quantity_0': '1',
                 'location_0': 'Sala', 'guardar_borrador': '1', 'csrf_token': http.Request.csrf_token(self)}
        Quote = self.env['safra.quote']
        antes = Quote.search([]).ids
        # Sin cliente no se guarda.
        res = self.url_open('/cotizador/submit', data=datos)
        self.assertIn('Elija el cliente', res.text)
        self.assertEqual(Quote.search([]).ids, antes)
        self.url_open('/cotizador/submit', data=dict(datos, cliente_id=self.empresa.id))
        quote = Quote.search([('id', 'not in', antes)])
        self.assertEqual((quote.partner_id, quote.user_id), (self.empresa, self.asesor))
        # El asesor la ve en sus cotizaciones.
        self.assertIn(quote.name, self.url_open('/mis-cotizaciones').text)
