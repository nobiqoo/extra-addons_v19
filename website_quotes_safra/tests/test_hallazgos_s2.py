# -*- coding: utf-8 -*-
"""Hallazgos del portal R-052 a R-079 (consolidado de Safra, 27-nov a 2-dic)."""
import io
from datetime import date

import openpyxl

from odoo import http
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from .test_ajustes_16 import Ajustes16Common
from .test_precio_sprint2 import Sprint2Common


def _pedido(env, partner=None):
    """Una cotización vacía (sin la persiana de prueba de los demás casos)."""
    partner = partner or env['res.partner'].create({'name': 'Cliente Hallazgos S2'})
    return env['safra.quote'].create({'partner_id': partner.id})


@tagged('post_install', '-at_install', 'safra')
class TestHallazgosS2(Ajustes16Common):

    # --- R-073: m² de impresión
    def test_estampado_m2_con_decimales_no_se_rechaza(self):
        quote = _pedido(self.env)
        vals = {'quote_id': quote.id, 'system_id': self.enrollable.id, 'fabric_id': self.tela.id,
                'color_id': self.blanco.id, 'width': 1.34, 'height': 1.45, 'quantity': 1,
                'design_print': True}
        linea = self.Line.create(vals)
        self.assertEqual(linea.print_m2, 1.94)
        issues = linea._validate_order([dict(vals, print_m2=1.94)], cross=False)
        self.assertNotIn('V_ESTAMPADO_M2', {i.get('code') for i in issues})
        # Un valor realmente menor al área sigue bloqueando.
        issues = linea._validate_order([dict(vals, print_m2=1.5)], cross=False)
        self.assertIn('V_ESTAMPADO_M2', {i.get('code') for i in issues})

    def test_estampado_m2_ajuste_condicion_guardada(self):
        """Una base con la condición vieja guardada en la regla también deja
        de rechazar 1.34 × 1.45 con 1.94 m² tras el ajuste."""
        regla = self.env['safra.validation.rule'].with_context(active_test=False).search(
            [('code', '=', 'V_ESTAMPADO_M2')], limit=1)
        regla.write({'active': True, 'condition_code': (
            "linea.design_print and ancho and alto and "
            "float(atributos.get('print_m2') or linea.print_m2 or 0) "
            "and float(atributos.get('print_m2') or linea.print_m2) < ancho * alto")})
        quote = _pedido(self.env)
        vals = {'quote_id': quote.id, 'system_id': self.enrollable.id, 'fabric_id': self.tela.id,
                'color_id': self.blanco.id, 'width': 1.34, 'height': 1.45, 'quantity': 1,
                'design_print': True, 'print_m2': 1.94, 'attribute_values': {'print_m2': 1.94}}
        codigos = lambda: {i.get('code') for i in self.Line._validate_order([vals], cross=False)}
        self.assertIn('V_ESTAMPADO_M2', codigos())
        regla._ajuste_estampado_m2()
        self.assertNotIn('V_ESTAMPADO_M2', codigos())

    # --- R-060 / R-074 / R-057: el resumen del pedido
    def test_resumen_secuencia_y_mando(self):
        quote = _pedido(self.env)
        base = {'quote_id': quote.id, 'system_id': self.enrollable.id, 'fabric_id': self.tela.id,
                'color_id': self.blanco.id, 'width': 1.0, 'height': 1.5, 'quantity': 1,
                'same_header': True, 'sequence_name': 'VENTANA 1'}
        uno = self.Line.create(dict(base, soporte_izq='MANDO', soporte_der='INDEP'))
        resumen = uno._resumen_portal()
        self.assertEqual(resumen['secuencia'], 'VENTANA 1')
        # El nombre de la secuencia sale aparte (primero y resaltado), no repetido.
        self.assertNotIn('Nombre secuencia', [c[0] for c in resumen['caracteristicas']])
        # Sin secuencia no hay nombre.
        suelta = self.Line.create(dict(base, same_header=False))
        self.assertEqual(suelta._resumen_portal()['secuencia'], '')

    def test_resumen_lamas_y_perfil_por_tela(self):
        quote = _pedido(self.env)
        for code in ('lamas_tela_1', 'lamas_tela_2', 'fabric_id_2', 'color_id_2'):
            if not self.panel.mapping_ids.filtered(lambda m, c=code: m.field_id.code == c):
                self.env['safra.system.field'].create({
                    'system_id': self.panel.id, 'field_id': self._campo(code).id})
        linea = self.Line.create({
            'quote_id': quote.id, 'system_id': self.panel.id, 'fabric_id': self.tela.id,
            'color_id': self.blanco.id, 'fabric_id_2': self.tela.id, 'color_id_2': self.gris.id,
            'width': 2.0, 'height': 2.0, 'quantity': 1,
            'attribute_values': {'lamas_tela_1': 2, 'lamas_tela_2': 4}})
        telas = linea._resumen_portal()['telas_detalle']
        self.assertEqual([(t['tela'], t['lamas']) for t in telas],
                         [('Tela Prueba Blanco Prueba', '2'), ('Tela Prueba Gris Prueba', '4')])
        # Un sistema sin lamas por tela no trae el detalle.
        otra = self.Line.create({'quote_id': quote.id, 'system_id': self.enrollable.id,
                                 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
                                 'width': 1.0, 'height': 1.0, 'quantity': 1})
        self.assertEqual(otra._resumen_portal()['telas_detalle'], [])


@tagged('post_install', '-at_install', 'safra')
class TestHallazgosS2Portal(HttpCase, Ajustes16Common):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.usuario = new_test_user(cls.env, login='safra_s2', groups='base.group_portal')

    def setUp(self):
        super().setUp()
        self.authenticate('safra_s2', 'safra_s2')

    def rpc(self, ruta, **params):
        return self.make_jsonrpc_request(ruta, params)

    def post(self, ruta, data=None, **kwargs):
        data = dict(data or {}, csrf_token=http.Request.csrf_token(self))
        return self.url_open(ruta, data=data, allow_redirects=False, **kwargs)

    # --- R-057: la posición del mando sale del soporte «Mando» de la secuencia
    def test_mando_de_la_secuencia(self):
        campo = self._campo('mando_position')
        if not self.enrollable.mapping_ids.filtered(lambda m: m.field_id == campo):
            self.env['safra.system.field'].create({'system_id': self.enrollable.id, 'field_id': campo.id})
        for valor in ('derecha', 'izquierda'):
            if valor not in campo.option_ids.mapped('value'):
                self.env['safra.field.option'].create({'field_id': campo.id, 'value': valor, 'name': valor})
        form = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id,
                'color_id_0': self.blanco.id, 'width_0': '1.0', 'height_0': '1.5', 'quantity_0': '1',
                'location_0': 'Sala', 'same_header_0': '1', 'sequence_name_0': 'S1',
                'soporte_izq_0': 'MANDO', 'soporte_der_0': 'INDEP',
                'system_id_1': self.enrollable.id, 'fabric_id_1': self.tela.id,
                'color_id_1': self.blanco.id, 'width_1': '1.0', 'height_1': '1.5', 'quantity_1': '1',
                'location_1': 'Sala', 'same_header_1': '1', 'sequence_name_1': 'S1',
                'soporte_izq_1': 'INDEP', 'soporte_der_1': 'MANDO'}
        res = self.post('/cotizador/submit', data=dict(form, guardar_borrador='1', quedarse='1',
                                                       cliente_id=self.usuario.partner_id.id))
        quote = self.env['safra.quote'].search([('partner_id', '=', self.usuario.partner_id.id)],
                                               order='id desc', limit=1)
        self.assertTrue(quote, res.text[:300])
        lineas = quote.line_ids.sorted('sequence')
        self.assertEqual(lineas.mapped('mando_position'), ['izquierda', 'derecha'])

    # --- 03-dic: Mismo cabezal sin soportes no se queda con «derecha» por defecto
    def test_mando_de_secuencia_sin_configurar(self):
        campo = self._campo('mando_position')
        if not self.enrollable.mapping_ids.filtered(lambda m: m.field_id == campo):
            self.env['safra.system.field'].create({'system_id': self.enrollable.id, 'field_id': campo.id})
        for valor in ('derecha', 'izquierda'):
            if valor not in campo.option_ids.mapped('value'):
                self.env['safra.field.option'].create({'field_id': campo.id, 'value': valor, 'name': valor})
        form = {'system_id_0': self.enrollable.id, 'fabric_id_0': self.tela.id,
                'color_id_0': self.blanco.id, 'width_0': '1.0', 'height_0': '1.5', 'quantity_0': '1',
                'location_0': 'Sala', 'same_header_0': '1', 'sequence_name_0': 'S1'}
        self.post('/cotizador/submit', data=dict(form, guardar_borrador='1', quedarse='1',
                                                 cliente_id=self.usuario.partner_id.id))
        quote = self.env['safra.quote'].search([('partner_id', '=', self.usuario.partner_id.id)],
                                               order='id desc', limit=1)
        self.assertFalse(quote.line_ids.mando_position)

    # --- R-074: el resumen trae el botón del configurador
    def test_resumen_con_boton_de_secuencia(self):
        quote = _pedido(self.env, self.usuario.partner_id)
        self.Line.create({'quote_id': quote.id, 'system_id': self.enrollable.id, 'fabric_id': self.tela.id,
                          'color_id': self.blanco.id, 'width': 1.0, 'height': 1.5, 'quantity': 1,
                          'same_header': True, 'sequence_name': 'VENTANA 1'})
        pagina = self.url_open('/mis-cotizaciones/%d' % quote.id).text
        self.assertIn('safra-seq-chip', pagina)
        self.assertIn('editar=%d&amp;secuencia=1' % quote.id, pagina)

    # --- R-054: los obligatorios que dependen de otro campo van con (*) y su nota
    def test_plantilla_obligatorio_condicional(self):
        mapa = self.enrollable.mapping_ids.filtered(lambda m: m.field_id.code == 'sequence_name')
        mapa.write({'required': True, 'depends_field_id': self._campo('same_header').id, 'depends_value': '1'})
        res = self.url_open('/cotizador/cargue/plantilla?system_id=%d' % self.enrollable.id)
        hoja = openpyxl.load_workbook(io.BytesIO(res.content))['Persianas']
        codigos = [c.value for c in hoja[2]]
        titulo = hoja.cell(row=1, column=codigos.index('sequence_name') + 1)
        self.assertTrue(titulo.value.endswith(' (*)'), titulo.value)
        self.assertIn('Obligatorio solo si', titulo.comment.text)
        self.assertIn('es Sí', titulo.comment.text)
        # Uno que siempre es obligatorio sigue con *, sin nota.
        ancho = hoja.cell(row=1, column=codigos.index('width') + 1)
        self.assertTrue(ancho.value.endswith(' *') and not ancho.value.endswith('(*)'))
        self.assertIsNone(ancho.comment)

    # --- R-054: la plantilla del cargue trae listas desplegables y los colores
    def test_plantilla_con_listas_y_colores(self):
        res = self.url_open('/cotizador/cargue/plantilla?system_id=%d' % self.enrollable.id)
        libro = openpyxl.load_workbook(io.BytesIO(res.content))
        self.assertIn('Colores', libro.sheetnames)
        colores = [(f[0], f[1]) for f in libro['Colores'].iter_rows(min_row=2, values_only=True)]
        self.assertIn((self.tela.name, 'Blanco Prueba'), colores)
        hoja = libro['Persianas']
        formulas = [v.formula1 for v in hoja.data_validations.dataValidation]
        self.assertTrue(any('OFFSET(Colores!' in (f or '') for f in formulas))
        # Las columnas de números (Ancho, Cantidad…) no tienen lista: se escribe
        # cualquier número sin aviso.
        codigos = [c.value for c in hoja[2]]
        letras = {openpyxl.utils.get_column_letter(codigos.index(c) + 1) for c in ('width', 'quantity')}
        con_lista = {str(r).split(':')[0].rstrip('0123456789') for v in hoja.data_validations.dataValidation
                     for r in v.sqref.ranges}
        self.assertFalse(letras & con_lista)


@tagged('post_install', '-at_install', 'safra')
class TestHallazgosS2Precios(Sprint2Common):

    # --- R-076: listas del mismo tipo y alcance con fechas cruzadas
    def test_listas_con_fechas_cruzadas(self):
        motor = self.variable('motor', 'unidad')
        self.opcion(self.enrollable, motor, 'motor', 'MWIFI', 500000)
        base = {'tipo': 'mes', 'aplica_a': 'accesorio', 'porcentaje': 10}
        nov = self.Descuento.create(dict(base, name='Descuentos Accesorios 112026',
                                         fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 12, 1)))
        nov.action_traer_accesorios()
        dic = self.Descuento.create(dict(base, name='Descuentos Accesorios 122026',
                                         fecha_inicio=date(2026, 12, 1), fecha_fin=date(2026, 12, 31)))
        # Al traer los mismos accesorios, el 1-dic regirían las dos.
        with self.assertRaises(ValidationError):
            dic.action_traer_accesorios()
        # Con noviembre hasta el 30, sí.
        nov.fecha_fin = date(2026, 11, 30)
        dic.action_traer_accesorios()
        with self.assertRaises(ValidationError):
            dic.fecha_inicio = date(2026, 11, 30)
        # Sin lista: el mismo accesorio no puede tener dos descuentos del mes el mismo día.
        general = self.Descuento.create(dict(base, name='Motores noviembre', variable_id=motor.id,
                                             fecha_inicio=date(2026, 11, 1), fecha_fin=date(2026, 11, 30)))
        with self.assertRaises(ValidationError):
            self.Descuento.create(dict(base, name='Motores otra', variable_id=motor.id,
                                       fecha_inicio=date(2026, 11, 15), fecha_fin=date(2026, 12, 15)))
        # Otro alcance (todos los accesorios) sí puede regir junto: manda el más específico o el mayor.
        self.Descuento.create(dict(base, name='Todos los accesorios', fecha_inicio=date(2026, 11, 15),
                                   fecha_fin=date(2026, 12, 15)))
        # Otros sistemas tampoco (p. ej. la promoción de un sistema y la de otro).
        self.Descuento.create(dict(base, name='Motores enrollable', variable_id=motor.id,
                                   system_ids=[(6, 0, self.enrollable.ids)],
                                   fecha_inicio=date(2026, 11, 15), fecha_fin=date(2026, 12, 15)))
        # Archivada no cuenta.
        general.active = False
        self.Descuento.create(dict(base, name='Motores diciembre', variable_id=motor.id,
                                   fecha_inicio=date(2026, 11, 15), fecha_fin=date(2026, 12, 15)))

    # --- R-077: solo «No Requiero Control» da el descuento del motor sin control
    def test_marca_no_requiero_control_una_vez(self):
        campo = self._campo('control')
        ref = self.env['safra.fabric'].create({'code': 'ZT-CTL-R077', 'name': 'Controles R-077 b',
                                               'category_id': campo.ref_category_id.id})
        Color = self.env['safra.fabric.color']
        noreq = Color.create({'fabric_id': ref.id, 'etiqueta': 'No Requiero Control'})
        otro = Color.create({'fabric_id': ref.id, 'code': 'ZT-SIN-R077', 'name': 'Sin control'})
        Color._marcar_descuento_sin_control()
        self.assertTrue(noreq.con_descuento_sin_control)
        self.assertFalse(otro.con_descuento_sin_control)

    # --- 02-dic (SH): una fila nueva sin sistema no deja sin precio a las demás
    def test_cada_opcion_toma_su_fila_mas_reciente(self):
        motor = self.variable('motor', 'unidad')
        cenefa = self.variable('zt_cenefa_forrada', 'unidad')
        nov = self.Linea.create({'system_id': False, 'variable_id': motor.id, 'field_id': self._campo('motor').id,
                                 'opcion_valor': 'MWIFI', 'opcion': 'Motor wifi', 'valor': 500000,
                                 'fecha_desde': date(2026, 11, 1)})
        dic = self.Linea.create({'system_id': False, 'variable_id': cenefa.id, 'opcion_valor': 'si',
                                 'opcion': 'Sí', 'valor': 11000, 'fecha_desde': date(2026, 12, 1)})
        rigen = self.Linea._bloque([('system_id', '=', False)], date(2026, 12, 2))
        self.assertIn(nov, rigen)
        self.assertIn(dic, rigen)
        # Antes de diciembre la de diciembre todavía no cobra.
        self.assertNotIn(dic, self.Linea._bloque([('system_id', '=', False)], date(2026, 11, 15)))
        # Sin ninguna fila vigente (ajuste 15), cada opción toma su siguiente vigencia.
        self.assertEqual(self.Linea._bloque([('id', 'in', (nov | dic).ids)], date(2026, 10, 15)), nov | dic)
        # Una fila más nueva de la misma opción reemplaza a la anterior.
        nuevo = nov.copy({'valor': 520000, 'fecha_desde': date(2026, 12, 1)})
        rigen = self.Linea._bloque([('system_id', '=', False)], date(2026, 12, 2))
        self.assertIn(nuevo, rigen)
        self.assertNotIn(nov, rigen)
        # Entre la fila del sistema y la sin sistema manda la más reciente; a igual vigencia, la del sistema.
        propia = nov.copy({'system_id': self.enrollable.id, 'valor': 450000, 'fecha_desde': date(2026, 11, 1)})
        vigentes = self.Linea._vigentes(self.enrollable, date(2026, 12, 2))
        self.assertIn(nuevo, vigentes)
        self.assertNotIn(propia, vigentes)
        propia.fecha_desde = date(2026, 12, 1)
        vigentes = self.Linea._vigentes(self.enrollable, date(2026, 12, 2))
        self.assertIn(propia, vigentes)
        self.assertNotIn(nuevo, vigentes)
