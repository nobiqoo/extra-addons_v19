# -*- coding: utf-8 -*-
from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from .common import SafraCommon


class PrecioCommon(SafraCommon):
    """Sprint 2.1 (tarea 13101): lista de precio base y cobro por sistema.
    Los valores son los de la plantilla de Safra (Plantilla_Listas_Precio_031126)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Base = cls.env['safra.precio.base']
        cls.enrollable.write({'unidad_cobro': 'm2', 'cobro_minimo_tipo': 'area', 'cobro_minimo': 1.0,
                              'cobro_ancho_min': 1.0, 'cobro_alto_min': 1.0, 'cobro_subsistemas': 1})
        cls.panel.write({'unidad_cobro': 'm2', 'cobro_minimo_tipo': 'area', 'cobro_minimo': 1.6,
                         'cobro_ancho_min': 1.0, 'cobro_alto_min': 1.0, 'cobro_subsistemas': 1})
        cls.precio(cls.enrollable, cls.tela, 58600)

    @classmethod
    def precio(cls, system, tela, valor, vigencia='112026', color=None):
        return cls.env['safra.precio.base'].create({
            'system_id': system.id, 'fabric_id': tela.id if tela else False,
            'color_id': color.id if color else False, 'precio': valor, 'vigencia': vigencia})

    def promo_mes(self, pct, system=None, tela=None, color=None, nombre='Promoción nov'):
        """25-nov: la promoción del mes de una tela es una línea de un
        Descuento de tipo Promoción del mes (antes, la columna «% promoción
        del mes» de la lista base)."""
        Descuento = self.env['safra.precio.descuento']
        promo = Descuento.search([('name', '=', nombre)], limit=1) or Descuento.create({
            'name': nombre, 'tipo': 'mes', 'aplica_a': 'persiana', 'porcentaje': 0,
            'fecha_inicio': date(2026, 11, 1), 'fecha_fin': date(2026, 11, 30)})
        Linea = self.env['safra.precio.descuento.linea']
        vals = {'descuento_id': promo.id, 'system_id': (system or self.enrollable).id,
                'fabric_id': (tela or self.tela).id, 'color_id': color.id if color else False}
        linea = Linea.search([(k, '=', v) for k, v in vals.items()])
        if linea:
            linea.porcentaje = pct
        else:
            Linea.create(dict(vals, porcentaje=pct))
        return promo

    def calcular(self, system, ancho, alto, telas, fecha=date(2026, 11, 15)):
        return self.Base.calcular(system, ancho, alto, telas, fecha=fecha)


@tagged('post_install', '-at_install', 'safra')
class TestPrecioBase(PrecioCommon):

    def test_enrollable_como_el_excel(self):
        # Guía 2.1, «Listo cuando»: 4 × 2 m en Blackout Pinpoint = 8 m² × $58.600 (celda N3).
        res = self.calcular(self.enrollable, 4, 2, [(self.tela, self.blanco)])
        self.assertEqual((res['cantidad'], res['precio']), (8.0, 468800))
        self.assertEqual(res['detalle'], '8,00 m² × $ 58.600 · lista desde 01/11/2026')
        self.assertFalse(res['faltan'])

    def test_cobro_minimo_por_area(self):
        # Mínimo 1 m² y al menos 1 m de ancho y de alto.
        self.assertEqual(self.calcular(self.enrollable, 0.5, 0.5, [(self.tela, self.blanco)])['cantidad'], 1.0)
        self.assertEqual(self.calcular(self.enrollable, 0.5, 3, [(self.tela, self.blanco)])['cantidad'], 3.0)
        # Panel: mínimo 1,6 m².
        self.precio(self.panel, self.tela, 118000)
        res = self.calcular(self.panel, 1, 1, [(self.tela, self.blanco)])
        self.assertEqual((res['cantidad'], res['precio']), (1.6, 188800))

    def test_cobro_minimo_por_alto(self):
        # Hanas y cortinas: el alto se lleva a 2,20 m antes de multiplicar.
        self.enrollable.write({'cobro_minimo_tipo': 'alto', 'cobro_minimo': 2.2})
        self.Base.search([('system_id', '=', self.enrollable.id)]).precio = 192000
        res = self.calcular(self.enrollable, 2, 2, [(self.tela, self.blanco)])
        self.assertEqual((res['cantidad'], res['precio']), (4.4, 844800))
        self.assertEqual(self.calcular(self.enrollable, 2, 3, [(self.tela, self.blanco)])['cantidad'], 6.0)

    def test_por_ml_y_por_unidad(self):
        s = self.enrollable
        s.write({'unidad_cobro': 'ml_alto', 'cobro_minimo_tipo': 'largo', 'cobro_minimo': 3.2})
        self.assertEqual(s._cantidad_cobrada(0.4, 2), 3.2)   # Lama vertical: mínimo 3,2 ml de alto
        self.assertEqual(s._cantidad_cobrada(0.4, 4), 4.0)
        s.write({'unidad_cobro': 'ml_ancho', 'cobro_minimo': 1.0})
        self.assertEqual(s._cantidad_cobrada(3, 2), 3.0)     # Riel armado: ml del ancho
        s.write({'unidad_cobro': 'unidad', 'cobro_minimo_tipo': False})
        self.assertEqual(s._cantidad_cobrada(3, 2), 1.0)

    def test_sistema_sin_tela(self):
        # Rieles armados: precio del sistema por ml, sin tela.
        self.enrollable.write({'unidad_cobro': 'ml_ancho', 'cobro_minimo_tipo': 'largo', 'cobro_minimo': 2.2})
        self.precio(self.enrollable, None, 85100)
        self.assertEqual(self.calcular(self.enrollable, 3, 2, [])['precio'], 255300)
        # Con una tela sin precio propio también toma el del sistema.
        self.assertEqual(self.calcular(self.enrollable, 3, 2, [(self.tela_sheer, self.sheer)])['precio'], 255300)

    def test_varias_telas_cobra_la_mas_cara(self):
        # Hoja PANEL: 2 × 2 m con cuatro telas, se cobra la de $118.000.
        precios = {self.tela: 101200, self.tela_pesada: 118000, self.tela_sheer: 102200}
        for tela, valor in precios.items():
            self.precio(self.panel, tela, valor)
        telas = [(self.tela, self.blanco), (self.tela_pesada, self.pesada), (self.tela_sheer, self.sheer)]
        res = self.calcular(self.panel, 2, 2, telas)
        self.assertEqual(res['precio'], 472000)
        self.assertIn('Tela Pesada', res['detalle'])

    def test_tela_sin_precio(self):
        res = self.calcular(self.enrollable, 2, 2, [(self.tela, self.blanco), (self.tela_sheer, self.sheer)])
        self.assertEqual(res['precio'], 0)
        self.assertEqual(len(res['faltan']), 1)
        self.assertIn('Sheer Prueba', res['faltan'][0])
        self.assertIn('Sin precio vigente', res['detalle'])
        # Una fila en 0 (por diligenciar) no cuenta como precio.
        self.precio(self.enrollable, self.tela_sheer, 0)
        self.assertEqual(self.calcular(self.enrollable, 2, 2, [(self.tela_sheer, self.sheer)])['precio'], 0)

    def test_dos_en_uno_suma_las_areas(self):
        # Guía 2.4: Blackout $58.600 y Sheer $91.200, 2,5 × 2 m: 10 m² × $91.200.
        self.enrollable.cobro_subsistemas = 2
        self.precio(self.enrollable, self.tela_sheer, 91200)
        telas = [(self.tela, self.blanco), (self.tela_sheer, self.sheer)]
        self.assertEqual(self.calcular(self.enrollable, 2.5, 2, telas)['precio'], 912000)
        # Si cambia la lista del mes cambia la tela más cara.
        self.Base.search([('fabric_id', '=', self.tela.id)]).precio = 95000
        res = self.calcular(self.enrollable, 2.5, 2, telas)
        self.assertEqual(res['precio'], 950000)
        self.assertIn('Tela Prueba', res['detalle'])

    def test_vigencia_mensual(self):
        self.precio(self.enrollable, self.tela, 50000, vigencia='102026')
        telas = [(self.tela, self.blanco)]
        self.assertEqual(self.calcular(self.enrollable, 1, 1, telas, date(2026, 11, 1))['precio'], 58600)
        self.assertEqual(self.calcular(self.enrollable, 1, 1, telas, date(2026, 10, 31))['precio'], 50000)
        # Diciembre sin lista: sigue la de noviembre.
        res = self.calcular(self.enrollable, 1, 1, telas, date(2026, 12, 1))
        self.assertEqual((res['precio'], res['vigencia']), (58600, 'desde 01/11/2026'))
        # Reunión 20-nov (ajuste 15): antes de la primera vigencia rige la
        # siguiente (p. ej. la lista del mes siguiente cargada antes de tiempo).
        res = self.calcular(self.enrollable, 1, 1, telas, date(2026, 9, 30))
        self.assertEqual((res['precio'], res['vigencia']), (50000, 'desde 01/10/2026'))

    def test_ancho_rollo_ignora_colores_sin_digitar(self):
        # El ancho del rollo de la lista toma el mayor de los colores con dato.
        sin_dato = self.env['product.template'].create({'name': 'Color Vacío Prueba'})
        self.env['safra.fabric.color'].create({'fabric_id': self.tela.id, 'product_tmpl_id': sin_dato.id})
        fila = self.env['safra.precio.base'].new({'system_id': self.enrollable.id, 'fabric_id': self.tela.id})
        self.assertEqual(fila.ancho_rollo, 2.5)

    def test_precio_del_color_manda(self):
        self.precio(self.enrollable, self.tela, 61000, color=self.gris)
        self.assertEqual(self.calcular(self.enrollable, 1, 1, [(self.tela, self.gris)])['precio'], 61000)
        self.assertEqual(self.calcular(self.enrollable, 1, 1, [(self.tela, self.blanco)])['precio'], 58600)

    def test_descuento_de_la_lista(self):
        # 25-nov: la lista base solo lleva el precio; la promoción del mes es un
        # Descuento con su lista de telas (el precio de lista no cambia).
        vista = self.Base.get_view(self.env.ref('website_quotes_safra.view_safra_precio_base_list').id, 'list')
        self.assertNotIn('descuento', vista['arch'])
        self.promo_mes(26.3)
        self.assertEqual(self.calcular(self.enrollable, 4, 2, [(self.tela, self.blanco)])['precio'], 468800)
        self.env['safra.precio.preparar']._preparar(self.enrollable, '122026', telas=False, variables=False)
        diciembre = self.Base.search([('system_id', '=', self.enrollable.id), ('vigencia', '=', '122026')])
        self.assertEqual(diciembre.precio, 58600)
        with self.assertRaises(ValidationError):
            self.promo_mes(120)

    def test_vigencia_invalida_y_duplicada(self):
        for codigo in ('132026', '11-26', '1126'):
            with self.assertRaises(ValidationError):
                self.precio(self.enrollable, self.tela_sheer, 1000, vigencia=codigo)
        with self.assertRaises(ValidationError):
            self.precio(self.enrollable, self.tela, 59000)
        self.assertEqual(self.precio(self.enrollable, self.tela, 59000, vigencia='122026').vigencia_nombre,
                         'desde 01/12/2026')

    def test_solo_telas_del_sistema(self):
        # La lista del sistema solo admite las telas que el portal ofrece en él.
        otra = self.env['safra.fabric'].create({'code': 'ZT-OTRA', 'name': 'Tela Otro Sistema',
                                                'system_ids': [(6, 0, self.panel.ids)]})
        fila = self.Base.new({'system_id': self.enrollable.id})
        self.assertIn(self.tela, fila.telas_sistema_ids._origin)
        self.assertNotIn(otra, fila.telas_sistema_ids._origin)
        with self.assertRaises(ValidationError):
            self.precio(self.enrollable, otra, 50000)
        # Fila nueva en la pestaña del sistema: el sistema llega en edición (NewId).
        en_edicion = self.env['safra.system'].new(origin=self.enrollable)
        fila = self.Base.new({'system_id': en_edicion.id})
        self.assertIn(self.tela, fila.telas_sistema_ids._origin)
        self.assertNotIn(otra, fila.telas_sistema_ids._origin)
        # También al cambiar el sistema de una fila que ya existe.
        fila = self.precio(self.panel, otra, 50000)
        with self.assertRaises(ValidationError):
            fila.system_id = self.enrollable
        # Sin tela: precio del sistema, siempre se puede.
        self.assertTrue(self.precio(self.enrollable, None, 255300))

    def test_precio_al_guardar_la_persiana(self):
        quote = self.env['safra.quote'].create({
            'partner_id': self.env['res.partner'].create({'name': 'Cliente Precio'}).id,
            'date': date(2026, 11, 5),
            'line_ids': [(0, 0, self.linea(width=4, height=2, quantity=2))]})
        quote.line_ids._guardar_precio_base()
        self.assertEqual(quote.line_ids.price_unit, 468800)
        self.assertEqual(quote.line_ids.price_total, 937600)
        self.assertIn('8,00 m²', quote.line_ids.precio_detalle)
        # Safra Express (sprint 1.6): +15 %.
        self.env['ir.config_parameter'].sudo().set_param('safra.express_pct', '15')
        quote.safra_express = True
        quote.line_ids._guardar_precio_base()
        self.assertEqual(quote.line_ids.price_unit, 539120)


@tagged('post_install', '-at_install', 'safra')
class TestPreparaVigencia(PrecioCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.campo = cls._campo('unificacion_mando')
        cls.variable = cls.env['safra.precio.variable'].create({
            'code': 'zt_unificacion', 'name': 'Unificación Prueba', 'forma_cobro': 'ml_ancho',
            'field_ids': [(6, 0, cls.campo.ids)], 'valor_defecto': 10500})
        cls.Linea = cls.env['safra.precio.variable.linea']
        cls.Preparar = cls.env['safra.precio.preparar']

    def lineas(self, vigencia):
        return self.Linea.search([('system_id', '=', self.enrollable.id),
                                  ('variable_id', '=', self.variable.id), ('vigencia', '=', vigencia)])

    def test_trae_telas_y_variables(self):
        self.Preparar._preparar(self.enrollable, '112026', copiar=False)
        telas = self.Base.search([('system_id', '=', self.enrollable.id), ('vigencia', '=', '112026')])
        self.assertEqual(set(telas.mapped('fabric_id')), {self.tela, self.tela_pesada, self.tela_sheer})
        # La que ya tenía precio lo conserva; las nuevas quedan en 0.
        self.assertEqual(telas.filtered(lambda r: r.fabric_id == self.tela).precio, 58600)
        self.assertEqual(set(telas.filtered(lambda r: r.fabric_id != self.tela).mapped('precio')), {0})
        opciones = self.enrollable._opciones_precio(self.campo)
        self.assertTrue(opciones)
        lineas = self.lineas('112026')
        self.assertEqual(sorted(lineas.mapped('opcion_valor')), sorted(v for v, _e in opciones))
        self.assertTrue(all(l.valor == 10500 and l.aplica for l in lineas))
        # Otra vez no duplica.
        self.Preparar._preparar(self.enrollable, '112026', copiar=False)
        self.assertEqual(len(self.lineas('112026')), len(opciones))

    def test_no_repite_opciones_al_preparar_otro_mes(self):
        # Opciones del campo en el sistema: X1 lo comparten dos etiquetas (como Safra
        # configura algunas referencias); X2 es de una sola. (La Unificación de mando
        # tiene una sola opción «Por salto de tubo»; aquí se usa como un campo de lista.)
        from unittest.mock import patch
        from ..models import safra_precio
        quitar = patch.dict(safra_precio.CAMPOS_CUALQUIER_VALOR, clear=True)
        quitar.start()
        self.addCleanup(quitar.stop)
        mapping = self.env['safra.system.field'].search([('system_id', '=', self.enrollable.id),
                                                         ('field_id', '=', self.campo.id)])
        Opcion = self.env['safra.system.field.option']
        Opcion.create([{'system_field_id': mapping.id, 'value': v, 'name': n}
                       for v, n in (('X1', 'Blanco'), ('X1', 'Negro'), ('X2', 'R16'))])
        self.Preparar._preparar(self.enrollable, '112026', copiar=False)
        self.assertEqual(len(self.lineas('112026')), 3)
        # La opción de un solo código cambió de nombre (o era de una referencia que se
        # archivó): al copiar a diciembre y traer las variables no se repite en 0.
        self.lineas('112026').filtered(lambda l: l.opcion_valor == 'X2').opcion = 'Unificación R16'
        self.Preparar._preparar(self.enrollable, '122026', copiar=True)
        dic = self.lineas('122026')
        self.assertEqual(len(dic), 3)
        self.assertEqual(dic.filtered(lambda l: l.opcion_valor == 'X2').opcion, 'Unificación R16')
        # Una etiqueta nueva para un código compartido sí es otra opción.
        Opcion.create({'system_field_id': mapping.id, 'value': 'X1', 'name': 'Gris'})
        self.Preparar._preparar(self.enrollable, '122026', copiar=True)
        self.assertEqual(sorted(self.lineas('122026').mapped('opcion')),
                         ['Blanco', 'Gris', 'Negro', 'Unificación R16'])

    def test_copia_la_vigencia_anterior(self):
        self.Preparar._preparar(self.enrollable, '112026', copiar=False)
        self.lineas('112026')[:1].valor = 12000
        self.Preparar._preparar(self.enrollable, '122026', copiar=True, telas=False, variables=False)
        dic = self.Base.search([('system_id', '=', self.enrollable.id), ('vigencia', '=', '122026')])
        self.assertEqual(dic.filtered(lambda r: r.fabric_id == self.tela).precio, 58600)
        self.assertEqual(len(dic), 3)
        self.assertEqual(sorted(self.lineas('122026').mapped('valor')),
                         sorted(self.lineas('112026').mapped('valor')))

    def test_no_copia_telas_que_ya_no_son_del_sistema(self):
        self.precio(self.enrollable, self.tela_sheer, 91200)
        self.tela_sheer.system_ids = self.panel
        self.Preparar._preparar(self.enrollable, '122026', copiar=True, telas=False, variables=False)
        dic = self.Base.search([('system_id', '=', self.enrollable.id), ('vigencia', '=', '122026')])
        self.assertIn(self.tela, dic.fabric_id)
        self.assertNotIn(self.tela_sheer, dic.fabric_id)

    def test_asistente_propone_el_mes_siguiente(self):
        hoy = self.env['safra.quote']._hoy_colombia()
        siguiente = date(hoy.year + hoy.month // 12, hoy.month % 12 + 1, 1)
        self.assertEqual(self.Preparar.new({}).vigencia, siguiente.strftime('%m%Y'))
        # Vigencias por rango: Desde el primero del mes siguiente; el código sigue sirviendo.
        self.assertEqual(self.Preparar.new({}).fecha_desde, siguiente)
        self.assertEqual(self.Preparar.new({}).vigencia_nombre, 'desde %s' % siguiente.strftime('%d/%m/%Y'))
        with self.assertRaises(ValidationError):
            self.Preparar.create({'system_ids': [(6, 0, self.enrollable.ids)], 'vigencia': '132026'})

    def test_asistente(self):
        wizard = self.Preparar.create({'system_ids': [(6, 0, self.enrollable.ids)], 'vigencia': '012027'})
        res = wizard.action_preparar()
        self.assertEqual(res['tag'], 'display_notification')
        self.assertTrue(self.Base.search_count([('system_id', '=', self.enrollable.id),
                                                ('vigencia', '=', '012027')]))
        # Si la vigencia ya existe no se prepara de nuevo: se avisa en qué sistemas.
        otra = self.Preparar.create({'system_ids': [(6, 0, (self.enrollable | self.panel).ids)],
                                     'vigencia': '012027'})
        n = self.Base.search_count([])
        with self.assertRaisesRegex(UserError, 'ya existe en:\\n• PRUEBA ENROLLABLE'):
            otra.action_preparar()
        self.assertEqual(self.Base.search_count([]), n)
        with self.assertRaises(ValidationError):
            self.Preparar.create({'system_ids': [(6, 0, self.enrollable.ids)], 'vigencia': '2027'})

    def test_completar_una_vigencia_que_ya_existe(self):
        self.Preparar._preparar(self.enrollable, '012027', copiar=False, variables=False)
        nueva = self.env['safra.fabric'].create({'code': 'ZT-NUEVA', 'name': 'Tela Nueva Prueba',
                                                 'system_ids': [(6, 0, self.enrollable.ids)]})
        self.Base.search([('system_id', '=', self.enrollable.id), ('vigencia', '=', '012027'),
                          ('fabric_id', '=', self.tela.id)]).precio = 61000
        wizard = self.Preparar.create({'system_ids': [(6, 0, self.enrollable.ids)], 'vigencia': '012027',
                                       'completar': True, 'traer_variables': False})
        wizard.action_preparar()
        enero = self.Base.search([('system_id', '=', self.enrollable.id), ('vigencia', '=', '012027')])
        self.assertIn(nueva, enero.fabric_id)
        # Lo que ya tenía la vigencia no cambia.
        self.assertEqual(enero.filtered(lambda r: r.fabric_id == self.tela).precio, 61000)

    def test_sin_listas_de_insumos(self):
        # El cotizador no usa listas de precios de Odoo: ni campo, ni menú, ni listas propias.
        self.assertNotIn('safra_unidad', self.env['product.pricelist.item']._fields)
        self.assertFalse(self.env.ref('website_quotes_safra.menu_safra_precio_listas', raise_if_not_found=False))
        for nombre in self.env['safra.system'].LISTAS_INSUMOS:
            self.assertFalse(self.env.ref('website_quotes_safra.%s' % nombre, raise_if_not_found=False))
        # En una base que ya las tenía se borran, salvo la que alguien usa.
        Pricelist, Data = self.env['product.pricelist'], self.env['ir.model.data']
        vacia = Pricelist.create({'name': 'Decorador'})
        usada = Pricelist.create({'name': 'Público', 'item_ids': [(0, 0, {'fixed_price': 1000})]})
        Data.create([{'module': 'website_quotes_safra', 'name': n, 'model': 'product.pricelist', 'res_id': r.id,
                      'noupdate': True}
                     for n, r in (('pricelist_safra_decorador', vacia), ('pricelist_safra_publico', usada))])
        self.env['safra.system']._quitar_listas_insumos()
        self.assertFalse(vacia.exists())
        self.assertFalse(Data.search_count([('module', '=', 'website_quotes_safra'),
                                            ('name', '=', 'pricelist_safra_decorador')]))
        self.assertTrue(usada.exists())

    def test_carga_inicial_una_vez(self):
        Param = self.env['ir.config_parameter'].sudo()
        Param.search([('key', '=', 'website_quotes_safra.ajuste_precios_21')]).unlink()
        System = self.env['safra.system']
        antes = self.Base.search([], order='id desc', limit=1).id
        antes_linea = self.env['safra.precio.variable.linea'].search([], order='id desc', limit=1).id
        self.env['safra.precio.variable'].search([('code', 'in', ('perfil', 'escuadras', 'sesgo', 'cargador'))]).unlink()
        System._ajuste_precios_21()
        catalogo = self.env['safra.precio.variable'].search(
            [('code', 'in', ('perfil', 'escuadras', 'sesgo', 'cargador'))])
        self.assertEqual(len(catalogo), 4)
        # Matriz: el sesgo y el cargador generan cobro (campos del cotizador).
        self.assertIn('requires_charger', catalogo.filtered(lambda v: v.code == 'cargador').field_ids.mapped('code'))
        # Reunión 13-nov: Safra sigue parametrizando; la carga inicial no
        # crea precios ni variables por sistema (los crea «Preparar vigencia»)
        # y el catálogo no trae valores de ejemplo.
        self.assertFalse(self.Base.search([('id', '>', antes)]))
        self.assertFalse(self.env['safra.precio.variable.linea'].search([('id', '>', antes_linea)]))
        self.assertFalse(any(catalogo.mapped('valor_defecto')))
        System._ajuste_precios_21()
        self.assertFalse(self.env['safra.precio.variable.linea'].search([('id', '>', antes_linea)]))


@tagged('post_install', '-at_install', 'safra')
class TestPrecioPortal(HttpCase, PrecioCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        new_test_user(cls.env, login='safra_precio', groups='base.group_portal,website_quotes_safra.group_safra_ver_detalle_precio')
        new_test_user(cls.env, login='safra_cliente', groups='base.group_portal')

    def test_ajax_precio(self):
        self.authenticate('safra_precio', 'safra_precio')
        hoy = self.env['safra.quote']._hoy_colombia()
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = '%02d%04d' % (hoy.month, hoy.year)
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'width': 4, 'height': 2})
        self.assertEqual((res['base'], res['price']), (468800, 468800))
        self.assertFalse(res['sin_precio'])
        self.assertIn('58.600', res['precio_detalle'])
        self.assertTrue(res['ver_detalle'])
        # Con una segunda tela sin precio no hay precio y se avisa.
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', {
            'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
            'telas': [[self.tela_sheer.id, self.sheer.id]], 'width': 4, 'height': 2})
        self.assertEqual(res['price'], 0)
        self.assertTrue(res['sin_precio'])

    def test_cliente_sin_detalle_del_precio(self):
        """El cliente ve el precio base, el % y el precio con descuento, como el
        portal actual de Safra; el detalle es del grupo «Ver cómo se calculó
        el precio»."""
        hoy = self.env['safra.quote']._hoy_colombia()
        self.Base.search([('system_id', '=', self.enrollable.id)]).vigencia = '%02d%04d' % (hoy.month, hoy.year)
        datos = {'system_id': self.enrollable.id, 'fabric_id': self.tela.id, 'color_id': self.blanco.id,
                 'width': 4, 'height': 2}
        self.authenticate('safra_cliente', 'safra_cliente')
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', datos)
        self.assertEqual((res['base'], res['price']), (468800, 468800))
        self.assertFalse(res['ver_detalle'])
        self.assertEqual((res['precio_detalle'], res['desglose'], res['avisos_precio']), ('', [], []))
        # El aviso de tela sin precio sí lo ve: explica por qué no hay precio.
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', dict(
            datos, telas=[[self.tela_sheer.id, self.sheer.id]]))
        self.assertTrue(res['sin_precio'])
        self.assertTrue(res['precio_detalle'])
        # Con el grupo ve el detalle.
        self.authenticate('safra_precio', 'safra_precio')
        res = self.make_jsonrpc_request('/cotizador/ajax/precio', datos)
        self.assertIn('58.600', res['precio_detalle'])

