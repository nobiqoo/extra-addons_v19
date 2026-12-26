# -*- coding: utf-8 -*-
"""Descuentos, vigencias Desde/Hasta y ajustes del portal."""
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from ..controllers.main import SafraQuoterController
from .test_precio_sprint2 import Sprint2Common


@tagged('post_install', '-at_install', 'safra')
class TestDescuentosVigencias(Sprint2Common):

    # --- Punto 4: vigencia por rango de fechas ------------------------------
    def test_vigencia_por_fechas(self):
        Base = self.env['safra.precio.base']
        telas = [(self.tela, self.blanco)]
        # La fila de siempre (código 112026) queda desde el 1 de noviembre, abierta.
        fila = Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela.id)])
        self.assertEqual((fila.fecha_desde, fila.fecha_hasta), (date(2026, 11, 1), False))
        # Una vigencia de un año, desde el 16 de noviembre.
        anual = Base.create({'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'precio': 70000,
                             'fecha_desde': date(2026, 11, 16), 'fecha_hasta': date(2027, 11, 15)})
        self.assertEqual((anual.vigencia, anual.vigencia_nombre), ('112026', '16/11/2026 → 15/11/2027'))
        precio = lambda dia: self.calcular(self.enrollable, 1, 1, telas, dia)['precio']
        self.assertEqual(precio(date(2026, 11, 15)), 58600)
        self.assertEqual(precio(date(2026, 11, 16)), 70000)
        self.assertEqual(precio(date(2027, 6, 1)), 70000)
        # Vencida la anual, vuelve a regir la abierta de noviembre.
        self.assertEqual(precio(date(2027, 11, 16)), 58600)
        with self.assertRaises(ValidationError):
            anual.fecha_hasta = date(2026, 11, 1)
        # Dos filas de la misma tela no pueden empezar el mismo día.
        with self.assertRaises(ValidationError):
            Base.create({'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'precio': 1,
                         'fecha_desde': date(2026, 11, 16)})

    def test_variables_por_fechas(self):
        motor = self.variable('motor', 'unidad')
        nov = self.opcion(self.enrollable, motor, 'motor', 'ZM1', 500000)
        self.assertEqual(nov.fecha_desde, date(2026, 11, 1))
        dic = self.Linea.create({'system_id': self.enrollable.id, 'variable_id': motor.id,
                                 'field_id': nov.field_id.id, 'opcion_valor': 'ZM1', 'opcion': 'ZM1',
                                 'valor': 600000, 'fecha_desde': date(2026, 12, 1),
                                 'fecha_hasta': date(2026, 12, 31)})
        vigentes = lambda dia: self.Linea._vigentes(self.enrollable, dia).filtered(
            lambda l: l.variable_id == motor)
        self.assertEqual(vigentes(date(2026, 11, 20)), nov)
        self.assertEqual(vigentes(date(2026, 12, 20)), dic)
        # Pasado diciembre, rige otra vez la abierta de noviembre.
        self.assertEqual(vigentes(date(2027, 1, 5)), nov)

    def test_preparar_vigencia_por_fechas(self):
        wizard = self.env['safra.precio.preparar'].create({
            'system_ids': [(6, 0, self.enrollable.ids)], 'fecha_desde': date(2027, 1, 1),
            'fecha_hasta': date(2027, 12, 31), 'traer_variables': False})
        wizard.action_preparar()
        nuevas = self.env['safra.precio.base'].search([('system_id', '=', self.enrollable.id),
                                                       ('fecha_desde', '=', date(2027, 1, 1))])
        self.assertTrue(nuevas)
        self.assertEqual(set(nuevas.mapped('fecha_hasta')), {date(2027, 12, 31)})
        self.assertEqual(set(nuevas.mapped('vigencia')), {'012027'})

    def test_paso_del_codigo_a_fechas(self):
        """Las filas que solo tenían el código mes-año quedan con Desde = el 1
        del mes (la actualización del módulo)."""
        fila = self.env['safra.precio.base'].search([('system_id', '=', self.enrollable.id)], limit=1)
        self.env.flush_all()
        self.env.cr.execute('UPDATE safra_precio_base SET fecha_desde = NULL, vigencia_orden = 202611 '
                            'WHERE id = %s', [fila.id])
        self.env.invalidate_all()
        self.env['safra.precio.base']._vigencias_a_fechas()
        self.assertEqual((fila.fecha_desde, fila.vigencia_orden), (date(2026, 11, 1), 20261101))

    # --- Punto 5: comentario de actualización -----------------------------
    def test_comentario_de_actualizacion(self):
        Base = self.env['safra.precio.base']
        fila = Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela.id)])
        Base.with_context(import_file=True).create([{
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'vigencia': '112026',
            'precio': 61000, 'comentario': 'Alza de proveedor'}])
        self.assertEqual((fila.precio, fila.comentario), (61000, 'Alza de proveedor'))
        self.assertFalse(fila.copy({'vigencia': '012027'}).comentario)

    # --- Punto 1: una persiana con sistema y sin referencia no se pierde ----
    def test_persiana_sin_referencia_se_avisa(self):
        post = {'system_id_0': str(self.enrollable.id), 'fabric_id_0': str(self.tela.id),
                'system_id_1': str(self.enrollable.id), 'system_id_2': ''}
        lineas = [{'sequence': 10, 'system_id': self.enrollable.id}]
        omitidas = SafraQuoterController()._persianas_omitidas(post, lineas)
        self.assertEqual([(o['line'], o['severity']) for o in omitidas], [(2, 'error')])

    # --- Punto 2: al editar, el diseño propio que ya tenía se conserva -------
    def test_diseno_guardado_se_conserva(self):
        quote = self.env['safra.quote'].create({'partner_id': self.cliente.id, 'line_ids': [(0, 0, {
            'system_id': self.enrollable.id, 'width': 2, 'height': 2, 'fabric_id': self.tela.id,
            'color_id': self.blanco.id, 'design_image': 'aW1hZ2Vu', 'design_filename': 'diseno.png'})]})
        guardada = quote.line_ids
        lineas = [{'sequence': 10}, {'sequence': 20}]
        post = {'diseno_de_0': str(guardada.id), 'diseno_de_1': '999999'}
        disenos = SafraQuoterController()._disenos_guardados(quote, post, lineas)
        self.assertEqual(list(disenos), [10])
        self.assertEqual(disenos[10][1], 'diseno.png')
        # Una cotización nueva no toma diseños de otra.
        self.assertFalse(SafraQuoterController()._disenos_guardados(None, post, lineas))

    # --- Punto 3: el cargue masivo revisa lo que el portal no deja pasar ----
    def test_cargue_revisa_obligatorios(self):
        m = self.enrollable.mapping_ids.filtered(lambda x: x.field_id.code == 'location')[:1]
        if not m:
            self.skipTest('El sistema de prueba no tiene Localización.')
        m.required = True
        linea = self.Line.new({'system_id': self.enrollable.id, 'width': 2, 'height': 2,
                               'fabric_id': self.tela.id, 'color_id': self.blanco.id})
        self.assertTrue(any('obligatorio' in e for e in linea._errores_cargue()))
        linea.location = 'Sala'
        self.assertFalse(any('obligatorio' in e and m.field_id.name in e for e in linea._errores_cargue()))

    # --- Punto 10: el precio sin descuento de cada accesorio --------------
    def test_accesorio_con_precio_de_lista(self):
        motor = self.variable('motor', 'unidad')
        self.opcion(self.enrollable, motor, 'motor', 'ZM2', 500000, descuento=20)
        calculo = self.calculo(width=2, height=2, motor='ZM2', has_motor=True)
        campo = calculo['por_campo'].get('motor')
        if not campo:
            self.skipTest('El sistema de prueba no cobra el motor por su campo.')
        self.assertEqual((campo['valor'], campo['lista']), (400000, 500000))

    # --- Punto 7: cliente final ---------------------------------------------
    def test_cliente_final(self):
        quote = self.env['safra.quote'].create({'partner_id': self.cliente.id, 'cliente_final': 'José Ignacio'})
        self.assertEqual(quote.cliente_final, 'José Ignacio')

    # --- Punto 8: % de descuento por variable ---------------------------------
    def test_porcentaje_por_variable(self):
        motor = self.variable('motor', 'unidad')
        self.opcion(self.enrollable, motor, 'motor', 'ZM3', 500000, descuento=20)
        calculo = self.calculo(width=2, height=2, motor='ZM3', has_motor=True)
        campo = calculo['por_campo'].get('motor')
        if not campo:
            self.skipTest('El sistema de prueba no cobra el motor por su campo.')
        self.assertIn('motor', campo['variables'])

    # --- Safra (1-dic): aviso en el resumen y telas de los 2 en 1 ----------
    def test_resumen_actualiza_precios_solo(self):
        """Hallazgo R-070: al abrir la cotización, las persianas con otro
        precio en las listas vigentes se actualizan solas y se informa."""
        quote = self.cotizacion([self.linea(width=2, height=2)])
        self.assertTrue(quote.editable_portal)
        self.assertEqual(quote._actualizar_precios_portal(), [])
        line = quote.line_ids
        antes = line.price_unit
        self.Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela.id)]).precio = 60000
        cambios = quote._actualizar_precios_portal()
        self.assertEqual([(c['line_id'], c['n'], c['antes']) for c in cambios], [(line.id, 1, round(antes))])
        self.assertEqual(line.price_unit, cambios[0]['ahora'])
        self.assertGreater(line.price_unit, antes)
        self.assertIn('Precios actualizados', quote.message_ids[:1].body)
        # Ya actualizada, no hay nada que avisar.
        self.assertEqual(quote._actualizar_precios_portal(), [])
        # Confirmada, el precio ya no cambia.
        self.Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela.id)]).precio = 65000
        quote.state = 'confirmed'
        quote.invalidate_recordset(['editable_portal'])
        self.assertEqual(quote._actualizar_precios_portal(), [])
        self.assertEqual(line.price_unit, cambios[0]['ahora'])

    def test_2en1_precio_y_descuento_del_subsistema(self):
        e = self.enrollable
        e.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        self.Base.search([('system_id', '=', e.id), ('fabric_id', '=', self.tela_sheer.id)]).unlink()
        self.precio(self.panel, self.tela_sheer, 91200)
        persiana = dict(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        # Sin precio de la tela 2 en el 2 en 1 ni sistema donde buscarla: se
        # cobra la tela 1 (5 m² × 58.600) y la 2 queda en 0, con $0 en su campo.
        calculo = self.calculo(**persiana)
        self.assertFalse(calculo['faltan'])
        self.assertEqual(calculo['precio'], 293000)
        self.assertEqual(calculo['por_campo']['fabric_id_2']['valor'], 0)
        self.assertEqual(calculo['por_campo']['fabric_id']['valor'], 293000)
        self.assertIn('sin precio vigente para Sheer Prueba', calculo['detalle'])
        # Con el sistema de la tela 2: 5 m² × 58.600 + 5 m² × 91.200.
        e.sistema_tela2_id = self.panel
        calculo = self.calculo(**persiana)
        self.assertEqual(calculo['precio'], 749000)
        # El detalle dice de qué sistema es el precio de cada tela.
        self.assertEqual(set(self.conceptos(calculo)) & {
            'Precio de lista · Tela Prueba (PRUEBA ENROLLABLE)', 'Precio de lista · Sheer Prueba (PRUEBA PANEL)'},
            {'Precio de lista · Tela Prueba (PRUEBA ENROLLABLE)', 'Precio de lista · Sheer Prueba (PRUEBA PANEL)'})
        # El precio propio del 2 en 1 manda sobre el del subsistema.
        self.precio(e, self.tela_sheer, 80000)
        self.assertEqual(self.calculo(**persiana)['precio'], 693000)
        # El descuento de la tela en el subsistema aplica si el 2 en 1 no tiene.
        promo = self.Descuento.create({'name': 'Sub', 'tipo': 'mes', 'porcentaje': 0, 'traer_colores': False,
                                       'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        self.env['safra.precio.descuento.linea'].create({'descuento_id': promo.id, 'system_id': self.panel.id,
                                                         'fabric_id': self.tela_sheer.id, 'porcentaje': 10})
        self.assertEqual(self.calculo(**persiana)['precio'], 693000 - 40000)
        self.env['safra.precio.descuento.linea'].create({'descuento_id': promo.id, 'system_id': e.id,
                                                         'fabric_id': self.tela_sheer.id, 'porcentaje': 20})
        self.assertEqual(self.calculo(**persiana)['precio'], 693000 - 80000)

    def test_2en1_tela_1_sin_precio(self):
        """En el 2 en 1, si la que no tiene precio es la tela 1, se cobra la 2
        y la 1 queda en 0; si ninguna tiene, la persiana queda sin precio."""
        e = self.enrollable
        e.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        self.Base.search([('system_id', '=', e.id), ('fabric_id', '=', self.tela.id)]).unlink()
        self.precio(e, self.tela_sheer, 80000)
        persiana = dict(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        calculo = self.calculo(**persiana)
        self.assertEqual(calculo['precio'], 400000)
        self.assertEqual((calculo['por_campo']['fabric_id']['valor'], calculo['por_campo']['fabric_id_2']['valor']),
                         (0, 400000))
        self.Base.search([('system_id', '=', e.id), ('fabric_id', '=', self.tela_sheer.id)]).unlink()
        calculo = self.calculo(**persiana)
        self.assertTrue(calculo['faltan'])
        self.assertEqual((calculo['precio'], calculo['campos_precio']), (0, ['fabric_id', 'fabric_id_2']))

    def test_2en1_sistemas_de_telas_de_safra(self):
        Sistema = self.env['safra.system']
        nombres = ('ENROLLABLE', 'ENROLLABLE PREMIUM', 'SHEER ELEGANCE', 'ENROLLABLE 2 EN 1', 'SHEER 2 EN 1')
        if Sistema.search_count([('name', 'in', nombres)]) < len(nombres):
            self.skipTest('La base no tiene los sistemas de Safra.')
        Sistema.search([('name', 'in', nombres)]).write({'sistema_tela1_id': False, 'sistema_tela2_id': False})
        Sistema._sistemas_de_telas_2en1()
        uno = lambda n: Sistema.search([('name', '=', n)], limit=1)
        self.assertEqual((uno('ENROLLABLE 2 EN 1').sistema_tela1_id, uno('ENROLLABLE 2 EN 1').sistema_tela2_id),
                         (uno('ENROLLABLE'), uno('ENROLLABLE PREMIUM')))
        self.assertEqual((uno('SHEER 2 EN 1').sistema_tela1_id, uno('SHEER 2 EN 1').sistema_tela2_id),
                         (uno('ENROLLABLE'), uno('SHEER ELEGANCE')))

    def test_referencia_sin_precio_muestra_cero(self):
        """Safra (1-dic): la tela sin precio (o en 0) muestra $0 junto a su
        campo en el portal; la que sí tiene precio, nada."""
        self.Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela_sheer.id)]).unlink()
        calculo = self.calculo(width=2, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        self.assertTrue(calculo['faltan'])
        self.assertEqual(calculo['campos_precio'], ['fabric_id_2'])
        self.Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela.id)]).precio = 0
        calculo = self.calculo(width=2, height=2)
        self.assertEqual((calculo['precio'], calculo['campos_precio']), (0, ['fabric_id']))

    def test_sistema_sin_precio_de_tela(self):
        """Hallazgos R-064 y R-068: un sistema que no se cobra por la tela
        (Abrazadera, Cuadro Lienzo) cobra solo sus variables y guarda la
        persiana sin ancho."""
        e = self.enrollable
        self.Base.search([('system_id', '=', e.id)]).unlink()
        variable = self.variable('zt_dimension', 'unidad')
        self.opcion(e, variable, valor=45042)
        self.assertTrue(self.calculo(width=2, height=2)['faltan'])
        e.cobro_sin_tela = True
        calculo = self.calculo(width=2, height=2)
        self.assertFalse(calculo['faltan'])
        self.assertIn(45042, self.conceptos(calculo).values())
        self.assertFalse([c for c in calculo['conceptos'] if c['grupo'] == 'base'])
        quote = self.cotizacion([dict(self.linea(), width=False, height=False)])
        self.assertEqual(quote.line_ids.width, 0)
        self.assertGreaterEqual(quote.line_ids.price_unit, 45042)

    def test_preparar_variables_sin_campo_sin_sistema(self):
        """Hallazgo R-051: las variables sin campo se preparan sin sistema si
        así estaban (o si son nuevas); las que Safra dejó con su sistema
        siguen con él."""
        sistema = self.env['safra.system'].search([('code', '=', '01')], limit=1)
        if not sistema:
            self.skipTest('La base no tiene el Enrollable de Safra (código 01).')
        Variable = self.env['safra.precio.variable']
        tubo = Variable.search([('code', '=', 'recargo_tubo')], limit=1) or self.variable('recargo_tubo', 'pct_persiana')
        self.Linea.search([('variable_id', '=', tubo.id)]).unlink()
        self.Linea.create({'variable_id': tubo.id, 'valor': 15, 'vigencia': '112026',
                           'condicion': '(not con_motor and ancho > 3) or (con_motor and ancho > 3.51)'})
        Preparar = self.env['safra.precio.preparar']
        Preparar._preparar_generales(sistema, date(2027, 1, 1))
        nuevas = self.Linea.search([('variable_id', '=', tubo.id), ('fecha_desde', '=', date(2027, 1, 1))])
        self.assertEqual([(l.system_id, l.valor) for l in nuevas], [(self.env['safra.system'], 15)])
        self.assertIn('con_motor', nuevas.condicion)
        # Otra vez: no duplica.
        Preparar._preparar_generales(sistema, date(2027, 1, 1))
        self.assertEqual(len(self.Linea.search([('variable_id', '=', tubo.id),
                                                ('fecha_desde', '=', date(2027, 1, 1))])), 1)
