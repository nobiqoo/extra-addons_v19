# -*- coding: utf-8 -*-
import re

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .test_precio_base import PrecioCommon

# Variables de Validaciones que no aplican al precio (se calcula persiana por
# persiana, sin las demás líneas ni el cálculo interno de una regla).
SOLO_VALIDACIONES = {'hallazgo', 'tramo', 'lineas', 'otras_lineas', 'secuencia_lineas', 'numero',
                     # Hallazgo R-088: datos de las validaciones del sistema.
                     'diseno_impresion', 'controles_del_motor', 'opciones_tela', 'opciones_tubo',
                     'opciones_dependencia', 'opcion_automatica', 'opciones_formula', 'panel',
                     'riel_curvo', 'canal_compartido', 'control_pedido', 'rollo', 'plano_segmentos'}


def documentadas(html):
    """Nombres que la ayuda muestra en <code>, con los rangos tela_2 … tela_5."""
    nombres = set(re.findall(r'<code>(\w+)', str(html)))
    for base in ('tela', 'color'):
        if '%s_2' % base in nombres and '%s_5' % base in nombres:
            nombres |= {'%s_%d' % (base, n) for n in range(2, 6)}
    return nombres


@tagged('post_install', '-at_install', 'safra')
class TestAyudaFormulas(PrecioCommon):
    """Las fórmulas de precio se escriben como las condiciones de Validaciones;
    una sola ayuda dice qué variables reciben, qué son y de dónde salen."""

    def _sin_campos(self, ctx):
        campos = set(self.env['safra.field'].with_context(active_test=False).search([]).mapped('code'))
        return {k for k in ctx if not k.startswith('_') and k not in campos}

    def test_validaciones_documenta_todas_las_variables(self):
        ctx = self.env['safra.quote.line']._contexto_ejemplo()
        html = self.env['safra.validation.rule'].new({}).ayuda_variables
        faltan = self._sin_campos(ctx) - documentadas(html)
        self.assertFalse(faltan, 'Variables de las condiciones sin ayuda: %s' % sorted(faltan))
        self.assertIn('De dónde sale', str(html))
        self.assertNotIn('precio_tela', str(html))

    def test_precio_documenta_todas_las_variables(self):
        ctx = self.env['safra.quote.line']._contexto_ejemplo_precio()
        html = self.env['safra.ayuda.formulas'].create({}).ayuda_formulas_precio
        faltan = self._sin_campos(ctx) - SOLO_VALIDACIONES - documentadas(html)
        self.assertFalse(faltan, 'Variables de las fórmulas de precio sin ayuda: %s' % sorted(faltan))
        for nombre in ('area', 'cantidad_cobrada', 'precio_tela', 'redondear', 'ancho', 'con_motor', 'pedido'):
            self.assertIn('<code>%s' % nombre, str(html))
        self.assertNotIn('<code>hallazgo', str(html))
        self.assertIn('Lista de precio base', str(html))
        # La misma ayuda en la pestaña Variables del sistema.
        self.assertEqual(self.enrollable.ayuda_formulas_precio, html)

    def test_pantallas_con_la_ayuda(self):
        accion = self.env.ref('website_quotes_safra.action_safra_ayuda_formulas')
        self.assertEqual((accion.res_model, accion.target), ('safra.ayuda.formulas', 'new'))
        for xmlid in ('view_safra_precio_variable_linea_list', 'view_safra_precio_variable_list'):
            vista = self.env.ref('website_quotes_safra.' + xmlid)
            self.assertIn('Cómo escribir las fórmulas', self.env[vista.model].get_view(vista.id, 'list')['arch'])
        self.assertIn('ayuda_formulas_precio', self.env['safra.system'].get_view(view_type='form')['arch'])
        self.assertIn('ayuda_variables', self.env['safra.validation.rule'].get_view(view_type='form')['arch'])

    def test_variable_que_no_existe(self):
        Variable = self.env['safra.precio.variable']
        variable = Variable.search([('code', '=', 'zt_ayuda')]) or Variable.create(
            {'code': 'zt_ayuda', 'name': 'Prueba ayuda', 'forma_cobro': 'unidad'})
        linea = self.env['safra.precio.variable.linea'].create({
            'system_id': self.enrollable.id, 'variable_id': variable.id, 'opcion': 'Prueba',
            'valor': 1000, 'vigencia': '112026',
            'condicion': 'not con_motor and ancho > 3 and precio_tela > 0',
            'formula_cantidad': 'redondear(ancho / 0.65) + cantidad_cobrada * 0'})
        def rechaza(registro, campo, valor, texto):
            with self.assertRaisesRegex(ValidationError, texto), self.env.cr.savepoint():
                registro.write({campo: valor})
            registro.invalidate_recordset()
        rechaza(linea, 'condicion', 'anchoo > 3', 'No existe la variable «anchoo»')
        rechaza(linea, 'formula_cantidad', 'precio_telaa * 2', 'No existe la variable «precio_telaa»')
        rechaza(linea, 'formula_cantidad', 'x = 2 * alto\ny = x', 'result')
        linea.formula_cantidad = 'x = 2 * alto\nresult = x'
        rechaza(variable, 'formula_cantidad', '2 * altoo', 'No existe la variable «altoo»')
        variable.formula_cantidad = '2 * alto'

    def test_formulario_de_la_variable(self):
        """Variables por sistema: cada fila abre un formulario con las fórmulas
        en el editor de código y la ayuda."""
        Linea = self.env['safra.precio.variable.linea']
        lista = self.env.ref('website_quotes_safra.view_safra_precio_variable_linea_list')
        self.assertIn('open_form_view', Linea.get_view(lista.id, 'list')['arch'])
        self.assertIn('open_form_view', self.env['safra.system'].get_view(view_type='form')['arch'])
        form = Linea.get_view(self.env.ref('website_quotes_safra.view_safra_precio_variable_linea_form').id, 'form')['arch']
        for campo in ('condicion', 'formula_cantidad', 'formula_cantidad_variable', 'ayuda_formulas_precio', 'valor', 'descuento'):
            self.assertIn('name="%s"' % campo, form)
        self.assertIn('list,form', self.env.ref('website_quotes_safra.action_safra_precio_variable_linea').view_mode)
        # Fórmulas de varias líneas: la condición y la cantidad son texto largo.
        self.assertEqual(Linea._fields['condicion'].type, 'text')
        self.assertEqual(Linea._fields['formula_cantidad'].type, 'text')
        variable = self.env['safra.precio.variable'].create(
            {'code': 'zt_form', 'name': 'Prueba formulario', 'forma_cobro': 'unidad', 'formula_cantidad': '2 * alto'})
        linea = Linea.create({'system_id': self.enrollable.id, 'variable_id': variable.id, 'opcion': 'X',
                              'valor': 1, 'vigencia': '112026'})
        self.assertEqual(linea.formula_cantidad_variable, '2 * alto')
        self.assertEqual(linea.display_name, '%s · Prueba formulario · X' % self.enrollable.name)

    def test_formulario_del_catalogo(self):
        """Catálogo de variables: cada fila abre un formulario con la cantidad
        en el editor de código, sus precios en cada sistema y la ayuda."""
        Variable = self.env['safra.precio.variable']
        lista = self.env.ref('website_quotes_safra.view_safra_precio_variable_list')
        self.assertIn('open_form_view', Variable.get_view(lista.id, 'list')['arch'])
        form = Variable.get_view(self.env.ref('website_quotes_safra.view_safra_precio_variable_form').id, 'form')['arch']
        for campo in ('forma_cobro', 'tipo', 'field_ids', 'valor_defecto', 'formula_cantidad', 'linea_ids',
                      'ayuda_formulas_precio'):
            self.assertIn('name="%s"' % campo, form)
        self.assertIn('list,form', self.env.ref('website_quotes_safra.action_safra_precio_variable').view_mode)
        self.assertTrue(Variable.new({}).ayuda_formulas_precio)

    def test_valores_de_los_campos_de_lista(self):
        campo = self.env['safra.field'].create({
            'code': 'apertura_prueba', 'name': 'Apertura prueba', 'field_type': 'selection',
            'section_id': self.env['safra.field.section'].search([], limit=1).id})
        self.env['safra.field.option'].create([{'field_id': campo.id, 'value': 'extremos', 'name': 'Extremos'}])
        self.env['safra.system.field'].create({'system_id': self.enrollable.id, 'field_id': campo.id})
        sf = self.env['safra.system.field'].create({'system_id': self.panel.id, 'field_id': campo.id})
        self.env['safra.system.field.option'].create({'system_field_id': sf.id, 'value': '3', 'name': 'Extremos'})
        valores = {v['code']: v for v in self.env['safra.ayuda.formulas.mixin']._valores_campos()}
        filas = dict(valores['apertura_prueba']['filas'])
        self.assertEqual(filas[self.enrollable.name], (('extremos', 'Extremos'),))
        self.assertEqual(filas[self.panel.name], (('3', 'Extremos'),))
        for html in (self.env['safra.validation.rule'].new({}).ayuda_variables,
                     self.env['safra.ayuda.formulas'].new({}).ayuda_formulas_precio):
            self.assertIn('Campos del cotizador: código y valores', str(html))
            self.assertIn('apertura_prueba', str(html))
            # Los campos que no son de lista también salen, con lo que valen.
            self.assertIn('True si está marcada', str(html))

    def test_los_campos_de_las_reglas_estan_en_la_ayuda(self):
        """Todo campo del cotizador que usa una condición de Validaciones sale
        en la ayuda con su código (23-nov: has_motor, same_header, motor…)."""
        import ast
        campos = {f.code for f in self.env['safra.field'].search([])}
        usados = set()
        for regla in self.env['safra.validation.rule'].search([('condition_code', '!=', False)]):
            try:
                arbol = ast.parse(regla.condition_code)
            except SyntaxError:
                continue
            usados |= {n.id for n in ast.walk(arbol) if isinstance(n, ast.Name) and n.id in campos}
        sistemas = set(self.env['safra.system.field'].search([('system_id.active', '=', True)]).mapped('field_id.code'))
        html = documentadas(self.env['safra.validation.rule'].new({}).ayuda_variables)
        faltan = (usados & sistemas) - html
        self.assertFalse(faltan, 'Campos de las reglas sin ayuda: %s' % sorted(faltan))

    def test_campos_en_las_demas_pantallas_de_formulas(self):
        """Ajustes, Máximo de lamas y Combinaciones muestran la misma tabla de
        campos; las fórmulas de las opciones del Catálogo de Campos, también."""
        for registro in (self.env['res.config.settings'].new({}), self.env['safra.lamas.rule'].new({}),
                         self.env['safra.panel.combo.rule'].new({})):
            self.assertIn('Campos del cotizador: código y valores', str(registro.ayuda_campos_formula))
        campo = self.env['safra.field'].search([], limit=1)
        self.assertIn('Campos del cotizador: código y valores', str(campo.ayuda_formulas))
