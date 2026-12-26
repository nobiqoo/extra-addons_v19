# -*- coding: utf-8 -*-
"""Tarea 13416 y reunión 13-nov: Safra exporta e importa sus listas de
precios y descuentos (por color y por combinación 2 en 1), historial de
cambios y motor en persianas alineadas."""
from datetime import date

from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from .test_precio_sprint2 import Sprint2Common

@tagged('post_install', '-at_install', 'safra')
class TestImportarListas(Sprint2Common):
    """Reunión 13-nov y revisión 17-nov: Safra no depende del formato de SAP;
    exporta las listas de Odoo a Excel, cambia precios y descuentos, y las
    vuelve a importar con la importación de Odoo."""

    def importar(self, model, campos, filas):
        # Como la pantalla de importar: historial apagado salvo que se marque
        # (en modo desarrollador); estas listas lo registran igual.
        env = self.env(context=dict(self.env.context, tracking_disable=True, import_file=True))
        res = env[model].load(campos, filas)
        self.env.cr.precommit.run()
        return res

    def exportar(self, records, campos):
        """Las filas como quedan en el Excel: texto (un sí/no como True/False)."""
        tipos = [records._fields[c.split('/')[0]].type if c != 'id' else 'char' for c in campos]

        def texto(valor, tipo):
            if tipo == 'boolean':
                return str(bool(valor))
            if valor is False or valor is None:
                return ''
            return valor.isoformat() if hasattr(valor, 'isoformat') else str(valor)

        return [[texto(v, t) for v, t in zip(fila, tipos)]
                for fila in records.with_context(import_compat=True).export_data(campos)['datas']]

    def test_exportar_y_volver_a_importar_la_lista_base(self):
        fila = self.Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela.id)])
        # Como lo exporta Odoo con «Quiero actualizar datos».
        campos = ['id', 'system_id/id', 'fabric_id/id', 'color_id/id', 'vigencia', 'precio']
        datos = self.exportar(fila, campos)
        datos[0][5] = '62000'
        res = self.importar('safra.precio.base', campos, datos)
        self.assertFalse(res['messages'], res['messages'])
        self.assertEqual(fila.precio, 62000)
        cambio = fila.message_ids.tracking_value_ids.filtered(lambda t: t.field_id.name == 'precio')
        self.assertEqual((cambio.old_value_float, cambio.new_value_float), (58600, 62000))

    def test_plantillas_de_exportar_vuelven_a_importarse(self):
        """Las plantillas de Acción › Exportar que trae el módulo: lo
        exportado se importa otra vez sin errores ni cambios."""
        self.Descuento.create({'name': 'Mes', 'tipo': 'mes', 'porcentaje': 20, 'fecha_inicio': date(2026, 11, 1),
                               'fecha_fin': date(2026, 11, 30), 'system_ids': [(6, 0, self.enrollable.ids)],
                               'fabric_ids': [(6, 0, self.tela.ids)], 'color_ids': [(6, 0, self.gris.ids)]})
        for xmlid in ('exportar_precio_base', 'exportar_variable_linea', 'exportar_descuento'):
            plantilla = self.env.ref('website_quotes_safra.%s' % xmlid)
            # «Deseo actualizar datos» pone el id de primero; la plantilla no lo
            # repite (19-nov: salía dos veces en el Excel).
            self.assertNotIn('id', plantilla.export_fields.mapped('name'), xmlid)
            campos = ['id'] + plantilla.export_fields.mapped('name')
            registros = self.env[plantilla.resource].search([], limit=20)
            self.assertTrue(registros, xmlid)
            antes = registros.read([c for c in campos if c != 'id'])
            res = self.importar(plantilla.resource, campos, self.exportar(registros, campos))
            self.assertFalse(res['messages'], (xmlid, res['messages']))
            self.assertEqual(registros.read([c for c in campos if c != 'id']), antes, xmlid)

    def test_importar_filas_nuevas_por_codigo(self):
        # La columna puede traer el código del sistema y de la referencia.
        res = self.importar('safra.precio.base', ['system_id', 'fabric_id', 'color_id', 'vigencia', 'precio'], [
            ['ZT01', 'ZT-TELA', '', '122026', '60000'],
            ['PRUEBA ENROLLABLE', 'Tela Prueba', 'Gris Prueba', '122026', '61000'],
        ])
        self.assertFalse(res['messages'], res['messages'])
        dic = self.Base.search([('vigencia', '=', '122026')])
        self.assertEqual(sorted(dic.mapped('precio')), [60000, 61000])
        self.assertEqual(dic.filtered('color_id').color_id, self.gris)
        res = self.calcular(self.enrollable, 4, 2, [(self.tela, self.gris)], fecha=date(2026, 12, 10))
        self.assertEqual(res['precio'], 488000)

    def test_importar_sin_id_actualiza_la_fila_de_la_vigencia(self):
        """Un Excel sin columna id sobre una vigencia que ya tiene sus filas
        (p. ej. en 0, de «Preparar vigencia»): las actualiza, no las repite."""
        fila = self.Base.search([('system_id', '=', self.enrollable.id), ('fabric_id', '=', self.tela.id)])
        res = self.importar('safra.precio.base', ['system_id', 'fabric_id', 'color_id', 'vigencia', 'precio'], [
            ['ZT01', 'ZT-TELA', '', fila.vigencia, '70000'],
            ['ZT01', 'ZT-TELA', 'Gris Prueba', fila.vigencia, '71000'],
        ])
        self.assertFalse(res['messages'], res['messages'])
        self.assertEqual(res['ids'][0], fila.id)
        self.assertEqual(fila.precio, 70000)
        self.assertEqual(self.Base.browse(res['ids'][1]).color_id, self.gris)
        self.assertEqual(self.Base.search_count([('system_id', '=', self.enrollable.id),
                                                 ('vigencia', '=', fila.vigencia)]), 2)

    def test_importar_color_que_se_repite_en_otras_telas(self):
        """El color llega por su nombre y el mismo nombre está en otras telas:
        se toma el de la tela de la fila."""
        otra = self.env['safra.fabric'].create({'code': 'ZT-OTRA', 'name': 'Otra Tela',
                                                'system_ids': [(6, 0, self.enrollable.ids)]})
        ajeno = self._color(otra, 'ZTGRI2', 'Gris Prueba')
        for tela, esperado in ((otra, ajeno), (self.tela, self.gris)):
            res = self.importar('safra.precio.base', ['system_id', 'fabric_id', 'color_id', 'vigencia', 'precio'],
                                [['ZT01', tela.code, 'Gris Prueba', '122026', '61000']])
            self.assertFalse(res['messages'], res['messages'])
            self.assertEqual(self.Base.browse(res['ids']).color_id, esperado)
        res = self.importar('safra.precio.descuento', ['name', 'tipo', 'porcentaje', 'fecha_inicio', 'fecha_fin',
                                                       'fabric_ids', 'color_ids'],
                            [['Gris', 'mes', '10', '2026-12-01', '2026-12-31', 'ZT-OTRA', 'Gris Prueba']])
        self.assertFalse(res['messages'], res['messages'])
        self.assertEqual(self.Descuento.browse(res['ids']).color_ids, ajeno)
        # Un color que la tela del descuento no tiene no se acepta.
        res = self.importar('safra.precio.descuento', ['name', 'tipo', 'porcentaje', 'fecha_inicio', 'fecha_fin',
                                                       'fabric_ids', 'color_ids'],
                            [['Otro', 'mes', '10', '2026-12-01', '2026-12-31', 'ZT-TELA', self.sheer.name]])
        self.assertIn('no es de las telas', res['messages'][0]['message'])

    def test_importar_no_deja_errores_de_la_lista(self):
        """Las mismas validaciones de la pantalla: color de otra tela, tela no
        asociada al sistema, referencia que no existe."""
        solo_panel = self.env['safra.fabric'].create({'code': 'ZT-SOLO-PANEL', 'name': 'Solo Panel',
                                                      'system_ids': [(6, 0, self.panel.ids)]})
        for fila in (['ZT01', 'ZT-TELA', self.sheer.name, '112026', '1'],
                     ['ZT01', solo_panel.code, '', '112026', '1'],
                     ['ZT01', 'ZT-NO-EXISTE', '', '112026', '1']):
            res = self.importar('safra.precio.base', ['system_id', 'fabric_id', 'color_id', 'vigencia', 'precio'],
                                [fila])
            self.assertTrue(res['messages'], fila)
            self.assertFalse(res['ids'], fila)

    def test_importar_descuentos_del_mes_y_del_cliente(self):
        """La lista del cliente lleva su NIT en la columna Clientes; quien
        importa un cambio queda como quien lo autorizó."""
        self.Param.set_param('safra.descuento_modo', 'mayor')
        self.cliente.vat = '900123456-7'
        campos = ['name', 'codigo_lista', 'tipo', 'porcentaje', 'fecha_inicio', 'fecha_fin', 'partner_ids',
                  'system_ids', 'fabric_ids', 'color_ids', 'fabric2_ids']
        res = self.importar('safra.precio.descuento', campos, [
            ['Promoción diciembre', '122026', 'Promoción del mes', '25', '2026-12-01', '2026-12-31', '',
             'ZT01', 'ZT-TELA', '', ''],
            ['Promoción diciembre', '122026', 'mes', '35', '2026-12-01', '2026-12-31', '',
             'ZT01', 'ZT-TELA', 'Gris Prueba', ''],
            ['Promoción diciembre', '122026', 'mes', '20', '2026-12-01', '2026-12-31', '',
             'ZT01', 'ZT-TELA', '', self.tela_sheer.code],
            ['Negociación cliente', 'C900123456', 'cliente', '30', '2026-12-01', '2027-05-31', '900123456-7',
             'ZT01', '', '', ''],
        ])
        self.assertFalse(res['messages'], res['messages'])
        nuevos = self.Descuento.browse(res['ids'])
        self.assertEqual(nuevos.mapped('tipo'), ['mes', 'mes', 'mes', 'cliente'])
        self.assertEqual(nuevos[1].color_ids, self.gris)
        self.assertEqual((nuevos[2].fabric_ids, nuevos[2].fabric2_ids), (self.tela, self.tela_sheer))
        self.assertEqual(nuevos[3].partner_ids, self.cliente)
        self.assertEqual(set(nuevos.mapped('autorizado_id')), {self.env.user})
        # Otro usuario cambia el % al volver a importar: queda él como quien lo autorizó.
        otro = new_test_user(self.env, 'gerente.descuentos', groups='base.group_system')
        datos = self.exportar(nuevos[0], ['id', 'porcentaje'])
        datos[0][1] = '30'
        res = self.Descuento.with_user(otro).with_context(import_file=True, tracking_disable=True).load(
            ['id', 'porcentaje'], datos)
        self.assertFalse(res['messages'], res['messages'])
        self.assertEqual((nuevos[0].porcentaje, nuevos[0].autorizado_id), (30, otro))
        self.env.cr.precommit.run()
        cambio = nuevos[0].message_ids.tracking_value_ids.filtered(lambda t: t.field_id.name == 'porcentaje')
        self.assertEqual((cambio.old_value_float, cambio.new_value_float), (25, 30))
        # Los descuentos importados se aplican como los de pantalla.
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = '122026'
        self.precio(self.enrollable, self.tela_sheer, 50000, vigencia='122026')
        quote = self.env['safra.quote'].create({'partner_id': self.cliente.id, 'date': date(2026, 12, 10)})

        def pct(**vals):
            return self.Line.new(dict(self.linea(width=4, height=2, **vals), quote_id=quote.id))._precio_calculo()['descuento']

        self.assertEqual(pct(color_id=self.gris.id), 35)
        self.assertEqual(pct(fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id), 30)


@tagged('post_install', '-at_install', 'safra')
class TestMotorAlineado(Sprint2Common):
    """Tarea 13416, punto 6: desde la segunda persiana alineada con motor en
    la misma localización, el motor lleva el descuento de Ajustes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        motor = cls.variable('motor', 'unidad')
        cls.opcion(cls.enrollable, motor, 'motor', 'MWIFI', 500000, opcion='Motor Wifi 6-28', descuento=17)
        cls.Param.set_param('safra.motor_alineado_pct', '10')

    def persiana(self, **vals):
        return self.linea(**dict({'width': 2, 'height': 2, 'has_motor': True, 'motor': 'MWIFI', 'aligned': True,
                                  'attribute_values': {'motor': 'MWIFI'}}, **vals))

    def motor(self, line):
        return next(c['valor'] for c in line.precio_desglose if c['variable'] == 'motor')

    def test_segunda_alineada_con_motor(self):
        quote = self.cotizacion([self.persiana(), self.persiana(), self.persiana(location='Alcoba'),
                                 self.persiana(aligned=False)])
        uno, dos, otra, sin_alinear = quote.line_ids
        self.assertEqual(self.motor(uno), 415000)          # 500.000 − 17 %
        self.assertEqual(self.motor(dos), 373500)          # R-065: 500.000 − 17 % − 10 %
        self.assertIn('por persiana alineada', next(
            c['calculo'] for c in dos.precio_desglose if c['variable'] == 'motor'))
        self.assertEqual(self.motor(otra), 415000)         # otra localización
        self.assertEqual(self.motor(sin_alinear), 415000)
        # En 0 no aplica.
        self.Param.set_param('safra.motor_alineado_pct', '0')
        quote.line_ids._guardar_precio_base()
        self.assertEqual(self.motor(dos), 415000)

    def test_sin_motor_en_la_primera(self):
        quote = self.cotizacion([self.persiana(has_motor=False, motor=False, attribute_values={}), self.persiana()])
        self.assertEqual(self.motor(quote.line_ids[1]), 415000)


@tagged('post_install', '-at_install', 'safra')
class TestMotorAlineadoPortal(HttpCase, Sprint2Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        new_test_user(cls.env, login='safra_alineado',
                      groups='base.group_portal,website_quotes_safra.group_safra_ver_detalle_precio')
        motor = cls.variable('motor', 'unidad')
        cls.opcion(cls.enrollable, motor, 'motor', 'MWIFI', 500000, opcion='Motor Wifi 6-28', descuento=17)
        cls.Param.set_param('safra.motor_alineado_pct', '10')

    def test_portal_manda_las_persianas_anteriores(self):
        self.authenticate('safra_alineado', 'safra_alineado')
        hoy = self.env['safra.quote']._hoy_colombia()
        vigencia = '%02d%04d' % (hoy.month, hoy.year)
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        self.Linea.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        linea = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id, 'color_id_0': self.blanco.id,
                 'width_0': '2', 'height_0': '2', 'quantity_0': '1', 'location_0': 'Sala',
                 'aligned_0': 'on', 'has_motor_0': 'on', 'motor_0': 'MWIFI'}

        def motor(previas):
            res = self.make_jsonrpc_request('/cotizador/ajax/precio', {
                'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
                'width': 2, 'height': 2, 'linea': linea, 'previas': previas})
            return next(c['valor'] for c in res['desglose'] if 'Motor' in c['concepto'])

        self.assertEqual(motor([]), 415000)
        self.assertEqual(motor([dict(linea)]), 373500)
        self.assertEqual(motor([dict(linea, location_0='Alcoba')]), 415000)
        # Las persianas pueden llegar sin «fabric_id_N» (la tela va aparte).
        sin_tela = {k: v for k, v in linea.items() if not k.startswith(('fabric_id', 'color_id'))}
        self.assertEqual(motor([sin_tela]), 373500)

    def test_portal_dos_en_uno_con_sus_dos_telas(self):
        """Reunión 13-nov: en el portal la segunda tela llega en `telas` y cada
        una se cobra con su precio."""
        self.authenticate('safra_alineado', 'safra_alineado')
        hoy = self.env['safra.quote']._hoy_colombia()
        vigencia = '%02d%04d' % (hoy.month, hoy.year)
        self.enrollable.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = vigencia
        self.precio(self.enrollable, self.tela_sheer, 91200, vigencia=vigencia)
        linea = {'system_id_0': self.enrollable.id, 'width_0': '2.5', 'height_0': '2', 'quantity_0': '1'}
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'telas': [[self.tela_sheer.id, self.sheer.id]], 'width': 2.5, 'height': 2, 'linea': linea})
        self.assertEqual(res['price'], 293000 + 456000)          # 5 m² de cada tela con su precio


@tagged('post_install', '-at_install', 'safra')
class TestReunion1311(Sprint2Common):
    """Reunión 13-nov (cierre Sprint 1, entendimiento de la lista de precios):
    los descuentos nunca se suman (gana el mayor), fin de colección, 2 en 1
    con cada tela a su precio, descuentos de accesorios, exhibición sumada
    al de la tela, motor sin control, unificación por saltos, aviso de
    vencimiento e informe de descuentos por pedido."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Param.set_param('safra.descuento_modo', 'mayor')
        cls.motor = cls.variable('motor', 'unidad')
        cls.op_motor = cls.opcion(cls.enrollable, cls.motor, 'motor', 'MWIFI', 500000, descuento=17)

    def nov(self, nombre, pct, **vals):
        return self.Descuento.create(dict({
            'name': nombre, 'tipo': 'mes', 'porcentaje': pct,
            'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)}, **vals))

    def motor_de(self, calculo):
        return next(c['valor'] for c in calculo['conceptos'] if c['variable'] == 'motor')

    def test_gana_el_mayor_sin_sumar(self):
        self.nov('Nov', 26.3)
        self.Descuento.create({'name': 'VIP', 'tipo': 'cliente', 'porcentaje': 10,
                               'partner_ids': [(6, 0, self.cliente.ids)]})
        calculo = self.calculo(width=4, height=2)
        self.assertEqual((calculo['descuento'], calculo['descuento_origen']), (26.3, 'del mes (Nov)'))
        # Fin de colección (sin fecha Hasta: hasta agotar existencias).
        self.Descuento.create({'name': 'Agotar Pinpoint', 'tipo': 'coleccion', 'porcentaje': 40,
                               'fecha_inicio': date(2026, 1, 1), 'fabric_ids': [(6, 0, self.tela.ids)]})
        calculo = self.calculo(width=4, height=2)
        self.assertEqual((calculo['descuento'], calculo['descuento_origen']),
                         (40, 'de fin de colección (Agotar Pinpoint)'))
        with self.assertRaises(ValidationError):
            self.Descuento.create({'name': 'Sin desde', 'tipo': 'coleccion', 'porcentaje': 10})

    def test_dos_en_uno_cada_tela_con_su_precio(self):
        # 2,5 × 2 m en dos subsistemas: 5 m² de cada tela con su precio.
        self.enrollable.write({'cobro_subsistemas': 2, 'cobro_telas': 'suma'})
        self.precio(self.enrollable, self.tela_sheer, 91200)
        self.nov('Pinpoint', 10, fabric_ids=[(6, 0, self.tela.ids)])
        vals = dict(width=2.5, height=2, fabric_id_2=self.tela_sheer.id, color_id_2=self.sheer.id)
        calculo = self.calculo(**vals)
        conceptos = self.conceptos(calculo)
        self.assertEqual(conceptos['Precio de lista · Tela Prueba (PRUEBA ENROLLABLE)'], 293000)
        self.assertEqual(conceptos['Precio de lista · Sheer Prueba (PRUEBA ENROLLABLE)'], 456000)
        self.assertEqual(calculo['precio'], 293000 * 0.9 + 456000)       # 10 % solo a la Pinpoint
        # La combinación 2 en 1 va sobre las dos telas.
        self.nov('Combo', 20, fabric_ids=[(6, 0, self.tela.ids)], fabric2_ids=[(6, 0, self.tela_sheer.ids)])
        self.assertEqual(self.calculo(**vals)['precio'], round((293000 + 456000) * 0.8))

    def test_descuento_del_mes_y_del_cliente_en_accesorios(self):
        attrs = {'attribute_values': {'motor': 'MWIFI', 'control': 'CTRL'}}
        self.assertEqual(self.motor_de(self.calculo(width=2, height=2, **attrs)), 415000)   # 17 % de la opción
        # La opción se elige de las que tienen precio en Variables por sistema.
        Opcion = self.env['safra.precio.opcion']
        mwifi = Opcion.search([('variable_id', '=', self.motor.id), ('valor', '=', 'MWIFI')])
        self.assertEqual(len(mwifi), 1)
        self.nov('Motores nov', 25, aplica_a='accesorio', variable_id=self.motor.id, opcion_ids=[(6, 0, mwifi.ids)])
        calculo = self.calculo(width=2, height=2, **attrs)
        self.assertEqual(self.motor_de(calculo), 375000)
        self.assertIn('descuento del mes (Motores nov)', next(
            c['calculo'] for c in calculo['conceptos'] if c['variable'] == 'motor'))
        # El del cliente, si es mayor; nunca se suman.
        self.Descuento.create({'name': 'Salir del motor viejo', 'tipo': 'cliente', 'porcentaje': 30,
                               'aplica_a': 'accesorio', 'variable_id': self.motor.id,
                               'partner_ids': [(6, 0, self.cliente.ids)]})
        self.assertEqual(self.motor_de(self.calculo(width=2, height=2, **attrs)), 350000)
        # El descuento de un accesorio no toca la tela.
        self.assertEqual(self.calculo(width=2, height=2, **attrs)['descuento'], 0)
        # 24-nov: sin Accesorio, el descuento es de todos los accesorios.
        todos = self.Descuento.create({'name': 'Todos los accesorios', 'tipo': 'cliente', 'porcentaje': 40,
                                       'aplica_a': 'accesorio'})
        self.assertEqual(self.motor_de(self.calculo(width=2, height=2, **attrs)), 300000)
        todos.action_archive()
        # Una opción de otro accesorio no se acepta.
        otra = Opcion.search([('variable_id', '!=', self.motor.id)], limit=1)
        with self.assertRaises(ValidationError):
            self.Descuento.create({'name': 'Otra', 'tipo': 'cliente', 'porcentaje': 5, 'aplica_a': 'accesorio',
                                   'variable_id': self.motor.id, 'opcion_ids': [(6, 0, otra.ids)]})

    def test_opciones_sin_repetir_por_sistema_ni_mes(self):
        """El catálogo de opciones tiene cada código una vez por accesorio,
        aunque esté en varios sistemas y vigencias."""
        linea = self.Linea.search([('variable_id', '=', self.motor.id), ('opcion_valor', '=', 'MWIFI')], limit=1)
        linea.copy({'system_id': self.panel.id})
        linea.copy({'vigencia': '122026'})
        Opcion = self.env['safra.precio.opcion']
        self.assertEqual(Opcion.search_count([('variable_id', '=', self.motor.id), ('valor', '=', 'MWIFI')]), 1)
        nuevo = linea.copy({'opcion_valor': 'MNUEVO', 'opcion': 'Motor nuevo'})
        self.assertEqual(Opcion.search([('valor', '=', 'MNUEVO')]).display_name, 'Motor nuevo (MNUEVO)')
        self.assertEqual(Opcion.name_search('MNUEVO', operator='=')[0][0], Opcion.search([('valor', '=', 'MNUEVO')]).id)
        self.assertTrue(nuevo)

    def test_formulas_en_la_plantilla_de_importar(self):
        # 19-nov: Campo, Condición y Cantidad van en la plantilla; en una base que
        # ya la tenía sin ellas, el ajuste las agrega al final.
        # Una base con la plantilla anterior (con id y sin las fórmulas).
        plantilla = self.env.ref('website_quotes_safra.exportar_variable_linea')
        plantilla.export_fields.filtered(lambda l: l.name in ('condicion', 'formula_cantidad')).unlink()
        plantilla.write({'export_fields': [(0, 0, {'name': 'id'})]})
        self.env['safra.system']._plantillas_importar()
        campos = plantilla.export_fields.mapped('name')
        self.assertTrue({'field_id', 'condicion', 'formula_cantidad'} <= set(campos))
        self.assertNotIn('id', campos)
        campos = ['id'] + campos
        # Exportar y volver a importar con otra condición y otra cantidad.
        self.op_motor.write({'condicion': 'con_motor', 'formula_cantidad': '1'})
        datos = self.op_motor.export_data(campos)['datas']
        # Como llega de una celda de Excel: texto.
        fila = {c: ('True' if v is True else '' if v in (False, None) else str(v)) for c, v in zip(campos, datos[0])}
        fila.update(condicion='con_motor and ancho > 3.51', formula_cantidad='result = 2 if ancho > 3 else 1')
        res = self.Linea.load(campos, [[fila[c] for c in campos]])
        self.assertFalse(res['messages'])
        self.assertEqual(self.op_motor.condicion, 'con_motor and ancho > 3.51')
        self.assertEqual(self.op_motor.formula_cantidad, 'result = 2 if ancho > 3 else 1')
        # Una condición mal escrita o en español no se importa y dice cuál es.
        fila.update(condicion='sin motor y ancho mayor a 3')
        with self.env.cr.savepoint():
            res = self.Linea.load(campos, [[fila[c] for c in campos]])
        self.assertTrue(res['messages'])
        self.assertIn('condición', res['messages'][0]['message'])
        self.assertEqual(self.op_motor.condicion, 'con_motor and ancho > 3.51')

    def test_precio_por_etiqueta_o_por_item(self):
        """20-nov (Safra): la variable elige si sus opciones de Referencias van
        por ítem (una fila por línea) o por etiqueta (una fila por Etiqueta,
        p. ej. todos los «Perfil Cuadrado»)."""
        categoria = self.env['safra.product.option'].create({'name': 'Perfiles prueba', 'type': 'ref_categoria'})
        ref = self.env['safra.fabric'].create({'code': 'ZT-PERF', 'name': 'Perfil Prueba', 'category_id': categoria.id})
        lineas = {}
        for code, nombre, etiqueta in (('ZTPC1', 'Cuadrado Blanco', 'Perfil Cuadrado'),
                                       ('ZTPC2', 'Cuadrado Cafe', 'Perfil Cuadrado'),
                                       ('ZTPL1', 'De Lujo Blanco', 'Perfil Lujo'),
                                       ('ZTPX1', 'Otro Blanco', False)):
            lineas[code] = self._color(ref, code, nombre)
            lineas[code].etiqueta = etiqueta
        campo = self.env['safra.field'].create({
            'code': 'zt_perfil_precio', 'name': 'Perfil precio', 'field_type': 'ref_categoria',
            'ref_category_id': categoria.id, 'section_id': self._campo('motor').section_id.id})
        self.env['safra.system.field'].create({'system_id': self.enrollable.id, 'field_id': campo.id})
        variable = self.variable('zt_perfil', 'unidad')
        variable.field_ids = [(6, 0, campo.ids)]
        Preparar = self.env['safra.precio.preparar']
        Preparar._preparar(self.enrollable, '112026', copiar=False, telas=False, solo_variables=variable)
        filas = self.Linea.search([('variable_id', '=', variable.id), ('system_id', '=', self.enrollable.id)])
        self.assertEqual(sorted(filas.mapped('opcion_valor')), ['ZTPC1', 'ZTPC2', 'ZTPL1', 'ZTPX1'])
        precios = {'ZTPC1': 10000, 'ZTPC2': 10000, 'ZTPL1': 20000, 'ZTPX1': 5000}
        for fila in filas:
            fila.valor = precios[fila.opcion_valor]

        def cobra(code):
            calculo = self.calculo(width=2, height=2, attribute_values={'zt_perfil_precio': code})
            return next((c['valor'] for c in calculo['conceptos'] if c['variable'] == 'zt_perfil'), 0)

        self.assertEqual(cobra('ZTPC2'), 10000)
        # Una fila para todos los sistemas (la del enrollable le gana).
        self.Linea.create({'variable_id': variable.id, 'field_id': campo.id, 'opcion_valor': 'ZTPC1',
                           'opcion': 'Cuadrado Blanco', 'valor': 9000, 'vigencia': '112026'})
        self.assertEqual(cobra('ZTPC1'), 10000)
        # Por etiqueta: una fila por etiqueta con el precio de sus líneas (eran iguales).
        variable.agrupar = 'etiqueta'
        general = self.Linea.search([('variable_id', '=', variable.id), ('system_id', '=', False),
                                     ('opcion_valor', '=like', 'eti:%')])
        self.assertEqual([(f.opcion_valor, f.valor) for f in general], [('eti:Perfil Cuadrado', 9000)])
        por_etiqueta = self.Linea.search([('variable_id', '=', variable.id), ('opcion_valor', '=like', 'eti:%'),
                                          ('system_id', '!=', False)])
        self.assertEqual(sorted((f.opcion_valor, f.opcion, f.valor) for f in por_etiqueta),
                         [('eti:Perfil Cuadrado', 'Perfil Cuadrado', 10000), ('eti:Perfil Lujo', 'Perfil Lujo', 20000)])
        # Un solo precio para todos los cuadrados; la fila por ítem ya no manda.
        por_etiqueta.filtered(lambda f: f.opcion == 'Perfil Cuadrado').valor = 12000
        self.assertEqual((cobra('ZTPC1'), cobra('ZTPC2'), cobra('ZTPL1')), (12000, 12000, 20000))
        # La línea sin etiqueta sigue por ítem.
        self.assertEqual(cobra('ZTPX1'), 5000)
        # En el desplegable de la opción sale la etiqueta.
        Opcion = self.env['safra.precio.opcion']
        Opcion._sincronizar()
        opcion = Opcion.search([('variable_id', '=', variable.id), ('valor', '=', 'eti:Perfil Cuadrado')])
        self.assertEqual(opcion.name, 'Perfil Cuadrado (por etiqueta)')
        self.assertIn(self.enrollable, opcion.system_ids)
        # De vuelta por ítem, manda otra vez la fila de cada línea.
        variable.agrupar = 'item'
        self.assertEqual(cobra('ZTPC1'), 10000)

    def test_variable_sin_sistema_aplica_a_todos(self):
        """20-nov (Safra): una fila de Variables por sistema sin sistema aplica a
        todos los sistemas; la del sistema con la misma opción tiene prioridad."""
        panel, enrollable = self.panel, self.enrollable
        self.precio(panel, self.tela, 101200)
        motor = self._campo('motor')
        codigo = 'MGEN'
        general = self.Linea.create({'variable_id': self.motor.id, 'field_id': motor.id, 'opcion_valor': codigo,
                                     'opcion': 'Motor general', 'valor': 300000, 'vigencia': '102026'})
        self.assertEqual(general.display_name, 'Todos los sistemas · Motor · Motor general')

        def cobra(system):
            calculo = self.calculo(system_id=system.id, width=2, height=2, fabric_id=self.tela.id,
                                   color_id=self.blanco.id, attribute_values={'motor': codigo})
            return next((c['valor'] for c in calculo['conceptos'] if c['variable'] == 'motor'), 0)

        # La fila general (de octubre) cobra en los sistemas que tienen el
        # campo, aunque el enrollable tenga su vigencia de noviembre.
        self.assertEqual((cobra(enrollable), cobra(panel)), (300000, 0))

        def en(system):
            # Pestaña Variables del sistema: la fila general y qué pasa con ella.
            system.invalidate_recordset(['precio_variable_general_ids'])
            general.invalidate_recordset(['en_sistema'])
            if general not in system.precio_variable_general_ids:
                return None
            return general.with_context(sistema_actual=system.id).en_sistema

        self.assertEqual((en(enrollable), en(panel)), ('cobra', None))
        self.assertIn('Cobra en este sistema', enrollable.precio_variables_generales_html)
        self.assertIn('No hay filas sin sistema', panel.precio_variables_generales_html)
        self.env['safra.system.field'].create({'system_id': panel.id, 'field_id': motor.id})
        self.assertEqual((cobra(enrollable), cobra(panel)), (300000, 300000))
        self.assertEqual(en(panel), 'cobra')
        # La del sistema gana en ese sistema.
        propia = self.opcion(enrollable, self.motor, 'motor', codigo, 350000, opcion='Motor general')
        self.assertEqual((cobra(enrollable), cobra(panel)), (350000, 300000))
        self.assertEqual((en(enrollable), en(panel)), ('reemplazada', 'cobra'))
        # Con «Aplica» apagado, el sistema no la cobra (no vuelve a la general).
        propia.aplica = False
        self.assertEqual((cobra(enrollable), cobra(panel)), (0, 300000))
        self.assertEqual(en(enrollable), 'reemplazada')
        propia.unlink()
        self.assertEqual(cobra(enrollable), 300000)
        self.assertEqual(en(enrollable), 'cobra')
        # Otra general de la misma opción y vigencia no se puede.
        with self.assertRaises(ValidationError), self.cr.savepoint():
            general.copy()
        # Preparar la vigencia no crea en el sistema la opción que tiene fila
        # general; copiar la anterior pasa también las generales.
        opciones = [v for v, _e in enrollable._opciones_precio(motor) if v]
        self.assertTrue(opciones)
        general.opcion_valor = opciones[0]
        Preparar = self.env['safra.precio.preparar']
        Preparar._preparar(enrollable, '122026', copiar=False, telas=False, solo_variables=self.motor)
        diciembre = self.Linea.search([('variable_id', '=', self.motor.id), ('system_id', '=', enrollable.id),
                                       ('vigencia', '=', '122026')])
        self.assertNotIn(opciones[0], diciembre.mapped('opcion_valor'))
        self.assertEqual(Preparar._copiar_generales('122026'), 1)
        self.assertEqual(Preparar._copiar_generales('122026'), 0)
        copia = self.Linea.search([('system_id', '=', False), ('vigencia', '=', '122026')])
        self.assertEqual((copia.opcion_valor, copia.valor), (opciones[0], 300000))
        # En pantalla, sin sistema el campo sale de la variable.
        from odoo.tests import Form
        self.motor.field_ids = [(6, 0, motor.ids)]
        with Form(self.Linea) as f:
            f.variable_id = self.motor
            f.fecha_desde = date(2027, 1, 1)
            self.assertEqual(f.field_id, motor)
            self.assertFalse(f.system_id)

    def test_opcion_del_portal_en_el_catalogo(self):
        """20-nov: en la pestaña de precios del Catálogo de variables la opción
        se mantiene al quitar el sistema y al elegir otra."""
        from odoo.tests import Form
        motor = self._campo('motor')
        variable = self.variable('zt_catalogo', 'unidad')
        variable.field_ids = [(6, 0, motor.ids)]
        fila = self.opcion(self.enrollable, variable, 'motor', 'ZTM1', 1000, opcion='Motor uno')
        otra = self.env['safra.precio.opcion'].create({'variable_id': variable.id, 'valor': 'ZTM2',
                                                       'name': 'Motor dos'})
        (fila.opcion_id | otra).write({'field_ids': [(6, 0, motor.ids)],
                                       'system_ids': [(6, 0, self.enrollable.ids)]})
        with Form(variable) as f:
            with f.linea_ids.edit(0) as linea:
                self.assertEqual(linea.opcion_id.valor, 'ZTM1')
                linea.system_id = self.env['safra.system']
                self.assertEqual((linea.opcion_valor, linea.opcion_id.valor), ('ZTM1', 'ZTM1'))
                linea.opcion_id = otra
                self.assertEqual((linea.opcion_valor, linea.opcion, linea.opcion_id), ('ZTM2', 'Motor dos', otra))
        self.assertEqual((fila.system_id, fila.opcion_valor, fila.opcion_id),
                         (self.env['safra.system'], 'ZTM2', otra))

    def test_opcion_se_elige_de_las_del_portal(self):
        """19-nov: en Variables por sistema la opción se elige de las que
        ofrece el portal en el sistema y el campo; el código se llena solo."""
        from odoo.tests import Form
        campo = self.env['safra.field'].create({
            'code': 'zt_control_precio', 'name': 'Control precio', 'field_type': 'ref_categoria',
            'ref_category_id': self.ctl_mono.fabric_id.category_id.id,
            'section_id': self._campo('motor').section_id.id})
        self.env['safra.system.field'].create({'system_id': self.enrollable.id, 'field_id': campo.id})
        accesorio = self.variable('accesorio_motor', 'unidad')
        accesorio.field_ids = [(6, 0, campo.ids)]
        unificacion = self.variable('unificacion', 'ml_ancho')
        unificacion.field_ids = [(6, 0, self._campo('unificacion_mando').ids)]
        Opcion = self.env['safra.precio.opcion']
        Opcion._sincronizar()
        multi = 'ref-%d' % self.ctl_multi.id
        opcion = Opcion.search([('variable_id', '=', accesorio.id), ('valor', '=', multi)])
        self.assertIn(self.enrollable, opcion.system_ids)
        self.assertNotIn(self.panel, opcion.system_ids)       # el panel no tiene el campo
        self.assertEqual(opcion.field_ids, campo)
        # Una referencia nueva de la categoría pide poner al día el catálogo.
        cron = self.env.ref('website_quotes_safra.cron_sincronizar_opciones_precio')
        antes = self.env['ir.cron.trigger'].search_count([('cron_id', '=', cron.id)])
        self.env.cr.precommit.data.pop('safra_opciones_precio', None)
        self.ctl_multi.write({'name': self.ctl_multi.name})
        self.assertGreater(self.env['ir.cron.trigger'].search_count([('cron_id', '=', cron.id)]), antes)

        with Form(self.Linea) as f:
            f.system_id = self.enrollable
            f.variable_id = accesorio
            f.fecha_desde = date(2026, 11, 1)
            self.assertEqual(f.field_id, campo)               # el único campo de la variable en el sistema
            f.opcion_id = opcion
            self.assertEqual((f.opcion_valor, f.opcion), (multi, opcion.name))
            # Otro campo: la opción del anterior se quita.
            accesorio.field_ids = [(4, self._campo('interruptor_rf').id)]
            f.field_id = self._campo('interruptor_rf')
            self.assertFalse(f.opcion_id or f.opcion_valor or f.opcion)
            f.field_id = campo
            f.opcion_id = opcion
            # Otro sistema sin el campo: se quitan el campo y la opción.
            f.system_id = self.panel
            self.assertFalse(f.field_id or f.opcion_valor)
            f.system_id = self.enrollable
            f.field_id = campo
            f.opcion_id = opcion
            f.valor = 59300
        fila = f.save()
        self.assertEqual((fila.opcion_valor, fila.opcion_id), (multi, opcion))
        # Unificación: la única opción es «Por salto de tubo» (*) y queda fija.
        with Form(self.Linea) as f:
            f.system_id = self.enrollable
            f.variable_id = unificacion
            f.fecha_desde = date(2026, 11, 1)
            self.assertEqual((f.opcion_valor, f.opcion), ('*', 'Por salto de tubo'))
            self.assertEqual(f.opcion_id.valor, '*')
            f.valor = 10500
        self.assertTrue(f.save().opcion_fija)
        # Importar sigue escribiendo el código.
        importada = self.opcion(self.enrollable, accesorio, 'zt_control_precio', '0', 0, opcion='Sin control')
        self.assertEqual(importada.opcion_id.valor, '0')

    def test_motor_sin_control(self):
        campo = self._campo('control')
        Mapping = self.env['safra.system.field'].with_context(active_test=False)
        if not Mapping.search_count([('system_id', '=', self.enrollable.id), ('field_id', '=', campo.id)]):
            Mapping.create({'system_id': self.enrollable.id, 'field_id': campo.id})
        self.Param.set_param('safra.motor_sin_control_pct', '5')
        noreq = self.control_no_requiero()
        sin = self.calculo(width=2, height=2, attribute_values={'motor': 'MWIFI', 'control': noreq})
        self.assertEqual(self.motor_de(sin), 394250)                   # R-065: 500.000 − 17 % − 5 %
        con = self.calculo(width=2, height=2, attribute_values={'motor': 'MWIFI', 'control': 'CTRL'})
        self.assertEqual(self.motor_de(con), 415000)
        # Hallazgo R-077: ni Control vacío ni «Sin control (canal de otra persiana)» lo llevan.
        for control in ('', '0'):
            self.assertEqual(self.motor_de(self.calculo(width=2, height=2, attribute_values={
                'motor': 'MWIFI', 'control': control})), 415000)
        # El portal manda '0' por la línea sin producto de la referencia de
        # controles que ofrece al motor («No Requiero Control»): lo lleva si
        # está marcada.
        categoria = self.env['safra.product.option'].search([('es_motor', '=', True)], limit=1)
        producto = self.env['product.template'].create({'name': 'Motor Wifi 6-28 (prueba)'})
        ref_motor = self.env['safra.fabric'].create({'code': 'ZT-MOT-R077', 'name': 'Motores R-077',
                                                     'category_id': categoria.id})
        self.env['safra.fabric.color'].create({'fabric_id': ref_motor.id, 'code': 'MWIFI',
                                               'name': 'Motor Wifi 6-28', 'product_tmpl_id': producto.id})
        sin_producto = self.env['safra.fabric.color'].search([
            ('fabric_id.category_id.es_control', '=', True), ('product_tmpl_id', '=', False)])
        sin_producto.con_descuento_sin_control = True
        self.assertEqual(self.motor_de(self.calculo(width=2, height=2, attribute_values={
            'motor': 'MWIFI', 'control': '0'})), 394250)
        sin_producto.con_descuento_sin_control = False
        self.assertEqual(self.motor_de(self.calculo(width=2, height=2, attribute_values={
            'motor': 'MWIFI', 'control': '0'})), 415000)
        sin_producto.con_descuento_sin_control = True
        self.Param.set_param('safra.motor_sin_control_pct', '0')
        self.assertEqual(self.motor_de(self.calculo(width=2, height=2, attribute_values={
            'motor': 'MWIFI', 'control': noreq})), 415000)

    def test_exhibicion_tope_del_motor_en_su_opcion(self):
        reglas = self.env['safra.validation.rule']._por_clave(['V_EXHIBICION_MOTOR_MAX'])
        reglas.write({'active': True})
        self.Param.set_param('safra.exhibicion.motor_adicional_max', '15')
        persiana = dict(exhibition=True, exhibicion_descuento_motor=12, has_motor=True, motor='MWIFI',
                        attribute_values={'motor': 'MWIFI'})
        self.assertNotIn('V_EXHIBICION_MOTOR_MAX', self.codigos([self.linea(**persiana)], cross=False))
        # Este motor solo admite 10 % más (17 % + 10 % = 27 %).
        self.op_motor.exhibicion_max = 10
        self.assertIn('V_EXHIBICION_MOTOR_MAX', self.codigos([self.linea(**persiana)], cross=False))

    def test_unificacion_por_saltos(self):
        from unittest.mock import patch
        unificacion = self.variable('unificacion', 'ml_ancho', formula='saltos_unificacion * ancho')
        # Una sola opción para cualquier tubo: el portal guarda el nombre del tubo.
        self.assertEqual(self.enrollable._opciones_precio(self._campo('unificacion_mando')),
                         [('*', 'Por salto de tubo')])
        self.opcion(self.enrollable, unificacion, 'unificacion_mando', '*', 10500, opcion='Por salto de tubo')
        # El código * es fijo: de solo lectura y no se acepta otro mientras aplique.
        fila = self.Linea.search([('variable_id', '=', unificacion.id), ('system_id', '=', self.enrollable.id)])
        self.assertTrue(fila.opcion_fija)
        with self.assertRaises(ValidationError):
            fila.opcion_valor = 'R24'
        Line = type(self.Line)
        vals = dict(width=3, height=2, attribute_values={'unificacion_mando': 'Tubo 2 1/2'})
        nombre = 'Unificacion (Por salto de tubo)'
        with patch.object(Line, '_saltos_unificacion', return_value=2):
            calculo = self.calculo(**vals)
            self.assertEqual(self.conceptos(calculo)[nombre], 63000)  # 2 × 3 m × 10.500
            self.assertEqual(next(c['calculo'] for c in calculo['conceptos'] if c['concepto'] == nombre),
                             '2 saltos × 3,00 m × $ 10.500')
        with patch.object(Line, '_saltos_unificacion', return_value=0):
            self.assertNotIn(nombre, self.conceptos(self.calculo(**vals)))
        # Sin tubo elegido no se cobra.
        with patch.object(Line, '_saltos_unificacion', return_value=2):
            self.assertNotIn(nombre, self.conceptos(self.calculo(width=3, height=2)))
        # Sin unificación elegida no hay saltos.
        self.assertEqual(self.Line.new(self.linea())._saltos_unificacion(), 0)

    def test_opciones_de_unificacion_pasan_a_una_por_salto(self):
        unificacion = self.variable('unificacion', 'ml_ancho', formula='saltos_unificacion * ancho')
        # Las opciones por tubo de antes (sin aplicar: con aplica, el código tiene que ser *).
        r16 = self.opcion(self.enrollable, unificacion, 'unificacion_mando', 'r16', 10500, opcion='R16', aplica=False)
        r24 = self.opcion(self.enrollable, unificacion, 'unificacion_mando', 'r24', 21000, opcion='R24', aplica=False)
        self.env['safra.system']._unificacion_por_salto()
        nueva = self.Linea.search([('system_id', '=', self.enrollable.id), ('variable_id', '=', unificacion.id),
                                   ('opcion_valor', '=', '*')])
        self.assertEqual((nueva.valor, nueva.opcion, nueva.aplica), (10500, 'Por salto de tubo', True))
        self.assertFalse((r16 | r24).filtered('aplica'))
        # Otra vez no duplica.
        self.env['safra.system']._unificacion_por_salto()
        self.assertEqual(self.Linea.search_count([('variable_id', '=', unificacion.id), ('opcion_valor', '=', '*'),
                                                  ('system_id', '=', self.enrollable.id)]), 1)

    def test_opciones_de_controles_con_el_valor_del_portal(self):
        """El portal guarda los controles por su línea («ref-<id>», «0» sin
        control): Variables por sistema usa los mismos valores y el control
        elegido se cobra."""
        campo = self.env['safra.field'].create({
            'code': 'zt_control_precio', 'name': 'Control precio', 'field_type': 'ref_categoria',
            'ref_category_id': self.ctl_mono.fabric_id.category_id.id,
            'section_id': self._campo('motor').section_id.id})
        valores = dict(self.enrollable._opciones_precio(campo))
        self.assertIn('ref-%d' % self.ctl_multi.id, valores)
        self.assertIn('0', valores)
        accesorio = self.variable('accesorio_motor', 'unidad')
        vieja = self.opcion(self.enrollable, accesorio, None, 'ZTCTL', 59300,
                            opcion=valores['ref-%d' % self.ctl_multi.id], field_id=campo.id)
        self.env['safra.system']._valores_opcion_portal()
        self.assertEqual(vieja.opcion_valor, 'ref-%d' % self.ctl_multi.id)
        calculo = self.calculo(width=2, height=2, attribute_values={'zt_control_precio': 'ref-%d' % self.ctl_multi.id})
        self.assertEqual(next(c['valor'] for c in calculo['conceptos'] if c['variable'] == 'accesorio_motor'), 59300)

    def test_vertical_irregular_sin_doble_recargo(self):
        """La lista de SAP trae la vertical irregular con su 30 %: el recargo
        del módulo queda sin aplicar (si Safra no lo cambió)."""
        irregular = self.variable('vertical_irregular', 'pct_base', 'recargo')
        linea = self.opcion(self.enrollable, irregular, None, False, 30, opcion='Sobre la vertical normal')
        cambiada = self.opcion(self.panel, irregular, None, False, 25, opcion='Sobre la vertical normal')
        self.env['safra.system']._ajuste_vertical_irregular()
        self.assertFalse(linea.aplica)
        self.assertIn('SAP', linea.nota)
        self.assertTrue(cambiada.aplica)

    def test_aviso_de_vencimiento(self):
        asesor = new_test_user(self.env, login='zt_asesor_venc', groups='base.group_user')
        self.cliente.user_id = asesor
        hoy = self.env['safra.quote']._hoy_colombia()
        from dateutil.relativedelta import relativedelta
        lista = self.Descuento.create({'name': 'Negociación', 'tipo': 'cliente', 'porcentaje': 30,
                                       'partner_ids': [(6, 0, self.cliente.ids)],
                                       'fecha_inicio': hoy - relativedelta(months=5),
                                       'fecha_fin': hoy + relativedelta(days=10)})
        lejana = self.Descuento.create({'name': 'Lejana', 'tipo': 'cliente', 'porcentaje': 30,
                                        'partner_ids': [(6, 0, self.cliente.ids)],
                                        'fecha_inicio': hoy + relativedelta(days=11),
                                        'fecha_fin': hoy + relativedelta(days=90)})
        self.Param.set_param('safra.aviso_vencimiento_dias', '30')
        self.Descuento._avisar_vencimientos()
        self.Descuento._avisar_vencimientos()
        self.assertEqual(lista.activity_ids.user_id, asesor)
        self.assertEqual(len(lista.activity_ids), 1)
        self.assertFalse(lejana.activity_ids)

    def test_informe_descuentos_por_pedido(self):
        self.nov('Nov', 26.3)
        quote = self.cotizacion([self.linea(width=4, height=2, quantity=2, attribute_values={'motor': 'MWIFI'})])
        conceptos = self.env['safra.precio.concepto'].search([('quote_id', '=', quote.id)])
        tela = conceptos.filtered(lambda c: c.grupo == 'base')
        self.assertEqual((tela.descuento_pct, tela.origen, tela.bruto), (26.3, 'del mes (Nov)', 2 * 468800))
        motor = conceptos.filtered(lambda c: c.variable == 'motor')
        self.assertEqual((motor.descuento_pct, motor.origen, motor.neto), (17, 'de la opción', 2 * 415000))
        self.assertAlmostEqual(sum(conceptos.mapped('neto')), 2 * quote.line_ids.price_unit, delta=2)
        # Se rehace al guardar otra vez.
        quote.line_ids._guardar_precio_base()
        self.assertEqual(len(self.env['safra.precio.concepto'].search([('quote_id', '=', quote.id)])),
                         len(conceptos))

    def test_ajuste_una_vez(self):
        from ..models import safra_reglas_17 as R17
        regla = self.env['safra.validation.rule']._por_clave(['V_EXHIBICION_DESCUENTO_MAX'])
        regla.condition_code = R17.EXHIBICION_CONDICION_ANTES
        self.Param.set_param('safra.descuento_modo', 'prioridad')
        self.env['safra.system']._ajuste_precios_13416()
        self.assertEqual(self.Param.get_param('safra.descuento_modo'), 'mayor')
        self.assertEqual(regla.condition_code, R17.EXHIBICION_CONDICION)
        # Lo que Safra ya cambió no se toca.
        regla.condition_code = 'exhibicion and descuento_exhibicion > 50'
        self.env['safra.system']._ajuste_precios_13416()
        self.assertEqual(regla.condition_code, 'exhibicion and descuento_exhibicion > 50')
