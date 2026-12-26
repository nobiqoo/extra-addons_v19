# -*- coding: utf-8 -*-
"""Ayudas para escribir las fórmulas de LdM sin saber programar: el catálogo de lo
que se puede usar (con sus valores posibles), la prueba de una fórmula con un caso
paso a paso y los avisos de valores mal escritos. Lo usan la vista previa del
formulario, «Armar con listas» y «Escribir con IA»."""
import ast
import difflib
import re

from markupsafe import Markup

from odoo import _, api, models
from odoo.fields import Command

from .comun import ErrorFormula, error_sintaxis, nombres_usados, normalizar, sin_textos
from .safra_component_group import COLORES_COORDINADOS
from .safra_formula_engine import TELAS_PORTAL

TIPOS_PERFIL = ['Estándar', 'Cuadrado', 'Lujo', 'Plus', 'Deluxe', 'Deluxe Nuevo']

# Variables propias de la LdM: (código, qué es, tipo, valores posibles).
PROPIAS = [
    ('ancho', 'Ancho de la persiana (m)', 'num', []),
    ('alto', 'Alto de la persiana (m)', 'num', []),
    ('cantidad', 'Unidades de la persiana', 'num', []),
    ('color', 'Color coordinado elegido', 'texto', list(COLORES_COORDINADOS)),
    ('perfil', 'Tipo de perfil elegido (campo Perfil o Perfil Sheer)', 'texto', TIPOS_PERFIL),
    ('perfil_2', '2 en 1: tipo de perfil de la segunda persiana', 'texto', TIPOS_PERFIL),
    ('cabezal', 'Cabezal elegido (vacío si no lleva)', 'texto', []),
    ('motorizado', 'Lleva motor', 'bool', []),
    ('accionamiento', 'Accionamiento', 'texto', ['Motor', 'Manual cadena']),
    ('extra_cadena', 'Lleva extra cadena', 'bool', []),
    ('riel_dividido', 'Lleva riel dividido', 'bool', []),
    ('lado_mando', 'Lado del mando', 'texto', ['izquierda', 'derecha']),
    ('enrolle', 'Enrollado', 'texto', ['Frente', 'Detrás']),
    ('adc', 'ADC de la tela 1 (m)', 'num', []),
    ('adc_2', 'ADC de la tela 2 (m)', 'num', []),
    ('ancho_rollo', 'Ancho del rollo de la tela (m)', 'num', []),
]
# Campos del cotizador que en la LdM ya son una variable propia (con otro nombre o
# valor): no se listan para no confundir; se usa la variable.
EQUIVALENTES = {
    'width': 'ancho', 'height': 'alto', 'quantity': 'cantidad', 'coordinado': 'color', 'has_motor': 'motorizado',
    'extra_chain': 'extra_cadena', 'mando_position': 'lado_mando', 'orientation': 'enrolle',
}
# portal('…'): campos que no salen de Referencias.
PORTAL_FIJOS = [
    ('tela', 'Tela 1 elegida'), ('tela_2', 'Tela 2 elegida'), ('tela_3', 'Tela 3 elegida'),
    ('tela_4', 'Tela 4 elegida'), ('tela_5', 'Tela 5 elegida'), ('motor', 'Motor elegido'),
]
# Campos de la fórmula que se prueban (se copian a la fórmula en memoria).
CAMPOS_PRUEBA = [
    'code', 'name', 'field_id', 'scope', 'system_ids', 'condition', 'product_type', 'product_id', 'product_expr',
    'validation_message', 'qty_expr', 'uom_id', 'rounding', 'rounding_digits', 'cut_qty_expr', 'cut_width_expr',
    'cut_height_expr', 'print_width_expr', 'print_height_expr', 'plant_note',
]
EXPRESIONES_PRUEBA = ['condition', 'product_expr', 'qty_expr', 'cut_qty_expr', 'cut_width_expr', 'cut_height_expr',
                      'print_width_expr', 'print_height_expr']


def _resultados(formula):
    """Valores que puede dar una variable del catálogo, leídos de su fórmula (las
    ramas de los if y los valores de las listas entre llaves). None si no se sabe."""
    try:
        cuerpo = ast.parse((formula or '').strip(), mode='eval').body
    except SyntaxError:
        return None
    res = []

    def visitar(nodo):
        if isinstance(nodo, ast.IfExp):
            visitar(nodo.body)
            visitar(nodo.orelse)
        elif isinstance(nodo, ast.Constant):
            res.append(nodo.value)
        elif isinstance(nodo, ast.Dict):
            for valor in nodo.values:
                visitar(valor)
        elif isinstance(nodo, ast.Subscript) and isinstance(nodo.value, ast.Dict):
            visitar(nodo.value)
        elif (isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Attribute) and nodo.func.attr == 'get'
              and isinstance(nodo.func.value, ast.Dict)):
            visitar(nodo.func.value)
            for arg in nodo.args[1:]:
                visitar(arg)
        else:
            res.append(None)

    visitar(cuerpo)
    return res


def texto_valor(valor):
    """Un valor como se escribe en una fórmula."""
    if isinstance(valor, float):
        return repr(round(valor, 4))
    if isinstance(valor, models.BaseModel):
        if not valor:
            return _('vacío')
        return repr(valor[:1].display_name) if len(valor) == 1 else repr(valor.mapped('display_name'))
    return repr(valor)


class SafraFormulaAyudante(models.AbstractModel):
    _name = 'safra.formula.ayudante'
    _description = 'Ayudas para escribir las fórmulas de LdM Safra'

    # ------------------------------------------------------------------ catálogo
    @api.model
    def _sistemas_ldm(self):
        sistemas = self.env['safra.system'].sudo().search([('formula_field_ids', '!=', False)])
        return sistemas or self.env['safra.system'].sudo().search([])

    @api.model
    def _catalogo(self, systems=None, ctx=None):
        """Todo lo que una fórmula puede usar, en orden: variables propias de la LdM,
        variables del catálogo y campos del cotizador de los sistemas. Cada una:
        {code, label, tipo ('num', 'texto', 'bool', 'otro'), valores [(valor, etiqueta)],
        origen ('ldm', 'catalogo', 'cotizador'), formula, valor (el del caso, si hay ctx)}."""
        systems = systems or self._sistemas_ldm()
        ctx = ctx or {}
        res, vistos = [], set()

        def agregar(dato):
            if dato['code'] in vistos:
                return
            vistos.add(dato['code'])
            dato['valor'] = ctx.get(dato['code'], None)
            res.append(dato)

        for code, label, tipo, valores in PROPIAS:
            agregar({'code': code, 'label': label, 'tipo': tipo, 'valores': [(v, v) for v in valores],
                     'origen': 'ldm', 'formula': ''})
        Engine = self.env['safra.formula.engine']
        variables = []
        for sistema in systems:
            variables += [v for v in Engine._variables_sistema(sistema) if v not in variables]
        for var in sorted(variables, key=lambda v: (v.sequence, v.id)):
            if var.code in vistos:
                continue
            posibles = [r for v in variables if v.code == var.code for r in (_resultados(v.formula) or [None])]
            textos = [p for p in posibles if isinstance(p, str)]
            numeros = [p for p in posibles if isinstance(p, (int, float)) and not isinstance(p, bool)]
            if var.code in ctx and ctx[var.code] is not None:
                valor = ctx[var.code]
                tipo = ('bool' if isinstance(valor, bool) else 'num' if isinstance(valor, (int, float))
                        else 'texto' if isinstance(valor, str) else 'otro')
            else:
                tipo = 'texto' if textos and not numeros else 'num' if numeros and not textos else 'otro'
            valores = []
            for t in textos:
                if t not in valores:
                    valores.append(t)
            otras = [v for v in variables if v.code == var.code]
            formula = '\n'.join(
                '%s%s' % (('[%s] ' % ', '.join(v.system_ids.mapped('name'))) if v.scope == 'especifica' else '',
                          v.formula) for v in otras)
            agregar({'code': var.code, 'label': var.name or var.code, 'tipo': tipo,
                     'valores': [(v, v) for v in valores] if tipo == 'texto' else [],
                     'origen': 'catalogo', 'formula': formula})
        tipos = {'boolean': 'bool', 'integer': 'num', 'float': 'num'}
        for campo in self.env['safra.validation.rule.prompt']._campos_prompt(systems):
            if campo['code'] in EQUIVALENTES:
                continue
            agregar({'code': campo['code'], 'label': campo['label'], 'tipo': tipos.get(campo['tipo'], 'texto'),
                     'valores': [(str(v), e) for v, e in campo['opciones']], 'origen': 'cotizador',
                     'formula': '', 'campo_tipo': campo['tipo']})
        return res

    @api.model
    def _portal_opciones(self, systems=None):
        """(código, rótulo) de lo que acepta portal('…'): telas, motor y los campos
        del cotizador que eligen una referencia."""
        res = list(PORTAL_FIJOS)
        vistos = {c for c, _l in res}
        for campo in self.env['safra.validation.rule.prompt']._campos_prompt(systems or self._sistemas_ldm()):
            if campo['tipo'] == 'ref_categoria' and campo['code'] not in vistos:
                vistos.add(campo['code'])
                res.append((campo['code'], campo['label']))
        return res

    @api.model
    def _grupos(self):
        """[(nombre, atributo, [valores])] de los grupos de insumo activos."""
        return [(g.name, g.attribute or '', g.line_ids.mapped('value'))
                for g in self.env['safra.component.group'].sudo().search([])]

    # ------------------------------------------------------------------ avisos
    @api.model
    def _avisos(self, vals, catalogo):
        """Valores que no coinciden con los posibles (perfil == 'Cuadrada'), grupos,
        portal y productos que no existen, decimales con coma. `vals`: dict con las
        expresiones de la fórmula."""
        por_codigo = {c['code']: c for c in catalogo}
        avisos = []
        grupos = {normalizar(g.name): g.name for g in self.env['safra.component.group'].sudo().search([])}
        portal = {normalizar(c): c for c, _l in self._portal_opciones()} | {k: k for k in TELAS_PORTAL}
        for campo in EXPRESIONES_PRUEBA:
            codigo = (vals.get(campo) or '').strip()
            if not codigo:
                continue
            # Si no se puede leer, el error de lectura ya explica la coma.
            if re.search(r'\d,\d', sin_textos(codigo)) and not error_sintaxis(codigo):
                avisos.append(_('«%s» tiene un número con coma: los decimales se escriben con punto (2.5, no 2,5).')
                              % codigo)
            try:
                arbol = ast.parse(codigo, mode='eval')
            except SyntaxError:
                try:
                    arbol = ast.parse(codigo, mode='exec')
                except SyntaxError:
                    continue
            for nodo in ast.walk(arbol):
                if isinstance(nodo, ast.Compare) and isinstance(nodo.left, ast.Name):
                    avisos += self._avisos_comparacion(nodo, por_codigo.get(nodo.left.id))
                elif isinstance(nodo, ast.Call) and isinstance(nodo.func, ast.Name) and nodo.args \
                        and isinstance(nodo.args[0], ast.Constant) and isinstance(nodo.args[0].value, str):
                    nombre, valor = nodo.func.id, nodo.args[0].value
                    if nombre == 'grupo' and normalizar(valor) not in grupos:
                        parecido = difflib.get_close_matches(normalizar(valor), list(grupos), n=1, cutoff=0.6)
                        avisos.append(_('No existe el grupo de insumo «%(g)s».%(s)s') % {
                            'g': valor, 's': (_(' ¿Quiso decir «%s»?') % grupos[parecido[0]]) if parecido else ''})
                    elif nombre == 'portal' and normalizar(valor).replace(' ', '_') not in portal:
                        avisos.append(_('portal(\'%s\'): no es un campo del cotizador ni una tela (tela, tela_2 … '
                                        'tela_5, motor).') % valor)
                    elif nombre == 'eti':
                        avisos += self._avisos_eti(nodo, valor, por_codigo)
                    elif nombre == 'producto' and not self.env['product.product'].sudo().search_count(
                            [('default_code', '=', valor.strip())], limit=1):
                        avisos.append(_('No existe el producto con código %s.') % valor)
        return list(dict.fromkeys(avisos))

    @api.model
    def _avisos_eti(self, nodo, campo, por_codigo):
        """eti('campo', 'Etiqueta'…): el campo debe ser del cotizador y las etiquetas, de sus opciones."""
        dato = por_codigo.get(normalizar(campo).replace(' ', '_'))
        if not dato or dato.get('origen') != 'cotizador':
            return [_("eti('%s'): no es un campo del cotizador.") % campo]
        etiquetas = {normalizar(e): e for _v, e in dato['valores'] if e}
        if not etiquetas:
            return []
        avisos = []
        for arg in nodo.args[1:]:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) \
                    and normalizar(arg.value) not in etiquetas:
                avisos.append(_("eti('%(c)s'): «%(e)s» no es una etiqueta del campo. Tiene: %(t)s.") % {
                    'c': campo, 'e': arg.value, 't': ', '.join(dict.fromkeys(etiquetas.values()))})
        return avisos

    @api.model
    def _avisos_comparacion(self, nodo, dato):
        if not dato:
            return []
        avisos = []
        constantes = []
        for comp in nodo.comparators:
            if isinstance(comp, ast.Constant):
                constantes.append(comp.value)
            elif isinstance(comp, (ast.Tuple, ast.List, ast.Set)):
                constantes += [e.value for e in comp.elts if isinstance(e, ast.Constant)]
        if dato['tipo'] == 'bool' and any(isinstance(c, str) for c in constantes):
            return [_('%(v)s es verdadero o falso: escriba «%(v)s» o «not %(v)s», sin comparar con un texto.')
                    % {'v': dato['code']}]
        if dato['tipo'] == 'num' and any(isinstance(c, str) for c in constantes):
            return [_('%s es un número: compárelo con un número sin comillas.') % dato['code']]
        valores = [str(v) for v, _e in dato['valores']]
        if dato['tipo'] != 'texto' or not valores:
            return []
        exactos = set(valores)
        normal = {normalizar(v): v for v in valores}
        for c in constantes:
            if not isinstance(c, str) or c in exactos or c == '':
                continue
            if normalizar(c) in normal:
                avisos.append(_("Escriba '%(b)s' exacto, con sus mayúsculas y tildes (no '%(c)s'): la comparación "
                                "distingue.") % {'b': normal[normalizar(c)], 'c': c})
            else:
                muestra = ', '.join("'%s'" % v for v in valores[:12]) + (' …' if len(valores) > 12 else '')
                avisos.append(_("'%(c)s' no es un valor de %(v)s. Valores: %(m)s.") % {
                    'c': c, 'v': dato['code'], 'm': muestra})
        return avisos

    # ------------------------------------------------------------------ prueba
    @api.model
    def _formula_en_memoria(self, formula, cambios=None):
        """La fórmula (o una vacía) con los cambios, sin guardar, para probarla."""
        vals = {}
        for campo in CAMPOS_PRUEBA:
            valor = formula[campo] if formula else False
            if isinstance(valor, models.BaseModel):
                valor = [Command.set(valor.ids)] if formula._fields[campo].type == 'many2many' else valor.id
            vals[campo] = valor
        for campo, valor in (cambios or {}).items():
            if isinstance(valor, models.BaseModel):
                valor = [Command.set(valor.ids)] if valor._name == 'safra.system' else valor.id
            vals[campo] = valor
        return self.env['safra.formula'].new(vals)

    @api.model
    def _caso_por_defecto(self, formula):
        return formula._sistemas_que_la_usan()._origin.formula_case_ids[:1] if formula.field_id else \
            self.env['safra.formula.case']

    @api.model
    def _contexto_caso(self, caso, estado=None):
        """(variables de la persiana del caso con las del catálogo, {variable: error},
        error al leer el caso). `estado` recibe los errores de las funciones."""
        Engine = self.env['safra.formula.engine']
        estado = {} if estado is None else estado
        try:
            ctx = Engine._contexto(caso._linea_virtual(), estado)
        except Exception as e:  # noqa: BLE001 — datos del caso incompletos
            return {}, {}, _('No se pudieron leer los datos del caso: %s') % e
        errores = {}
        for var in Engine._variables_sistema(caso.system_id):
            try:
                ctx[var.code] = Engine._evaluar_expresion(var.formula, ctx, estado, _('Variable %s') % var.code)
            except ErrorFormula as e:
                errores[var.code] = str(e)
        return ctx, errores, False

    @api.model
    def _probar(self, formula, caso):
        """Prueba la fórmula con el caso, parte por parte, sin detenerse en el primer
        error. Devuelve {pasos: [(parte, texto, ok)], valores: [(código, valor)],
        errores, avisos, aplica, catalogo, ctx}."""
        Engine = self.env['safra.formula.engine']
        res = {'pasos': [], 'valores': [], 'errores': [], 'avisos': [], 'aplica': None, 'ctx': {}}
        if not caso:
            return res
        estado = {}
        ctx, errores_variables, error = self._contexto_caso(caso, estado)
        if error:
            res['errores'].append(error)
            return res
        res['ctx'] = ctx
        usados = []
        for campo in EXPRESIONES_PRUEBA:
            usados += [n for n in nombres_usados(formula[campo]) if n not in usados]
        for nombre in usados:
            if nombre in errores_variables:
                res['errores'].append(errores_variables[nombre])
            elif nombre in ctx and not callable(ctx[nombre]):
                res['valores'].append((nombre, ctx[nombre]))

        def evaluar(parte, campo, numero=False, defecto=0.0):
            sintaxis = error_sintaxis(formula[campo]) if '\n' not in (formula[campo] or '').strip() else False
            if sintaxis:
                res['errores'].append('%s: %s' % (parte, sintaxis.split('\n')[0]))
                res['pasos'].append((parte, sintaxis.split('\n')[0], False))
                return False, None
            try:
                if numero:
                    return True, Engine._numero(formula[campo], ctx, estado, parte, defecto)
                return True, Engine._evaluar_expresion(formula[campo], ctx, estado, parte)
            except ErrorFormula as e:
                res['errores'].append(str(e))
                res['pasos'].append((parte, str(e).split(': ', 1)[-1], False))
                return False, None

        aplica = True
        if (formula.condition or '').strip():
            ok, valor = evaluar(_('Aplica si'), 'condition')
            if not ok:
                return res
            aplica = bool(valor)
            res['pasos'].append((_('Aplica si'), _('Sí: con este caso la fórmula entra.') if aplica else
                                 _('No: con este caso la fórmula no entra.'), True))
        res['aplica'] = aplica
        if formula.product_type == 'validacion':
            res['pasos'].append((_('Validación'), (_('Se cumple: la persiana queda en revisión con «%s».')
                                                   % (formula.validation_message or '')) if aplica else
                                 _('No se cumple: la persiana sigue sin revisión.'), True))
            return res
        if not aplica:
            return res
        producto = self.env['product.product']
        if formula.product_type == 'fijo':
            producto = formula.product_id
            if not producto:
                res['errores'].append(_('Producto: elija el producto.'))
                res['pasos'].append((_('Producto'), _('Falta elegir el producto.'), False))
        else:
            ok, valor = evaluar(_('Producto'), 'product_expr')
            if ok:
                try:
                    producto = Engine._a_producto(valor)
                except ErrorFormula as e:
                    res['errores'].append(str(e))
                if not producto:
                    res['errores'].append(_('Producto: la fórmula de producto no dio un producto (dio %s).')
                                          % texto_valor(valor))
                    res['pasos'].append((_('Producto'), _('No dio un producto.'), False))
        if producto:
            res['pasos'].append((_('Producto'), '%s' % producto.display_name, True))
        ok, cantidad = evaluar(_('Cantidad'), 'qty_expr', numero=True, defecto=1.0)
        if ok:
            final = Engine._redondear(cantidad, formula)
            unidad = formula.uom_id or producto.uom_id
            texto = '%s %s' % (texto_valor(round(final, 4)), unidad.name or '')
            if round(final, 6) != round(cantidad, 6):
                texto = _('%(c)s → %(f)s (redondeo %(r)s)') % {
                    'c': texto_valor(round(cantidad, 4)), 'f': texto,
                    'r': dict(formula._fields['rounding'].selection).get(formula.rounding, '').lower()}
            if formula.uom_id and producto and formula.uom_id != producto.uom_id:
                if formula.uom_id._has_common_reference(producto.uom_id):
                    texto += _(' = %(c)s %(u)s del producto') % {
                        'c': texto_valor(round(formula.uom_id._compute_quantity(final, producto.uom_id, round=False),
                                               4)), 'u': producto.uom_id.name}
                else:
                    res['errores'].append(_('Unidad: %(f)s no se convierte a %(p)s, la unidad del producto.') % {
                        'f': formula.uom_id.name, 'p': producto.uom_id.name})
            if final <= 0:
                texto += _(' · con 0 o menos el componente no se lleva')
            res['pasos'].append((_('Cantidad'), texto, final > 0))
        medidas = []
        for parte, campo in ((_('Cortes'), 'cut_qty_expr'), (_('Ancho de corte'), 'cut_width_expr'),
                             (_('Alto de corte'), 'cut_height_expr'), (_('Ancho de estampado'), 'print_width_expr'),
                             (_('Alto de estampado'), 'print_height_expr')):
            if (formula[campo] or '').strip():
                ok, valor = evaluar(parte, campo, numero=True)
                if ok:
                    medidas.append('%s %s' % (parte.lower(), int(valor) if campo == 'cut_qty_expr' and valor == int(
                        valor) else texto_valor(round(valor, 3))))
        if medidas:
            res['pasos'].append((_('Corte'), ' · '.join(medidas), True))
        return res

    @api.model
    def _html_prueba(self, formula, caso):
        """La prueba como HTML para el formulario y los asistentes."""
        return self._revisar(formula, caso)['html']

    @api.model
    def _revisar(self, formula, caso, todos=False, con_errores=True):
        """Prueba con el caso y avisos: {'html', 'errores', 'avisos'}. Con `todos`, los
        errores incluyen los del primer caso de cada sistema que usa la fórmula. Sin
        `con_errores`, el HTML no repite la lista de errores (quien llama ya la muestra)."""
        if not formula.field_id:
            return {'errores': [], 'avisos': [], 'html': Markup('<p class="text-muted mb-0">%s</p>') % _(
                'Elija el campo general para probar la fórmula con un caso.')}
        if not caso:
            return {'errores': [], 'avisos': [], 'html': Markup('<p class="text-muted mb-0">%s</p>') % _(
                'Los sistemas que usan esta fórmula no tienen casos de prueba: se cargan con la plantilla de Excel '
                '(hoja Valores de prueba).')}
        res = self._probar(formula, caso)
        catalogo = self._catalogo(formula._sistemas_que_la_usan(), res['ctx'])
        res['avisos'] = self._avisos({c: formula[c] for c in EXPRESIONES_PRUEBA}, catalogo)
        errores = ['%s: %s' % (caso.name, e) for e in res['errores']]
        if todos:
            casos = formula._sistemas_que_la_usan()._origin.formula_case_ids
            for sistema in casos.system_id:
                otro = casos.filtered(lambda c: c.system_id == sistema)[:1]
                if otro != caso._origin:
                    errores += ['%s (%s): %s' % (otro.name, sistema.name, e)
                                for e in self._probar(formula, otro)['errores']]
        partes = [Markup('<div class="text-muted mb-1">%s</div>') % _(
            'Caso «%(c)s» de %(s)s: %(a)s × %(h)s m%(o)s') % {
            'c': caso.name, 's': caso.system_id.name, 'a': caso.ancho, 'h': caso.alto,
            'o': (' · %s' % caso.attributes) if caso.attributes else ''}]
        if res['errores'] and con_errores:
            partes.append(Markup('<div class="alert alert-danger py-1 px-2 mb-1"><b>%s</b><ul class="mb-0">%s</ul>'
                                 '</div>') % (_('Hay que corregir:'), Markup('').join(
                                     Markup('<li>%s</li>') % e for e in res['errores'])))
        if res['avisos']:
            partes.append(Markup('<div class="alert alert-warning py-1 px-2 mb-1"><b>%s</b><ul class="mb-0">%s</ul>'
                                 '</div>') % (_('Revise:'), Markup('').join(
                                     Markup('<li>%s</li>') % a for a in res['avisos'])))
        filas = Markup('').join(
            Markup('<tr><th class="pe-2 text-nowrap">%s</th><td><span class="%s">%s</span> %s</td></tr>') % (
                parte, 'text-success' if ok else 'text-danger', '✔' if ok else '✘', texto)
            for parte, texto, ok in res['pasos'])
        if filas:
            partes.append(Markup('<table class="table table-sm table-borderless mb-1"><tbody>%s</tbody></table>')
                          % filas)
        if res['aplica'] is False and formula.product_type != 'validacion':
            otros = self._casos_que_aplican(formula, caso)
            partes.append(Markup('<div class="text-muted">%s</div>') % (
                (_('Elija un caso en el que aplique para ver el producto y la cantidad: %s.') % ', '.join(otros))
                if otros else _('No aplica en ningún caso de prueba de estos sistemas.')))
        if res['valores']:
            partes.append(Markup('<div class="text-muted">%s %s</div>') % (_('Valores con este caso:'), Markup(
                ' · ').join(Markup('<code>%s = %s</code>') % (k, texto_valor(v)) for k, v in res['valores'])))
        return {'html': Markup('<div class="small">%s</div>') % Markup('').join(partes),
                'errores': list(dict.fromkeys(errores)), 'avisos': res['avisos']}

    # ------------------------------------------------------------------ valores que puede usar
    @api.model
    def _html_valores(self, systems, ctx=None):
        """Tablas de lo que se puede usar: variables con sus valores, grupos de insumo
        con sus valores y lo que acepta portal('…')."""
        catalogo = self._catalogo(systems, ctx)
        tipos = {'num': _('número'), 'texto': _('texto'), 'bool': _('verdadero / falso'), 'otro': ''}
        filas = Markup('').join(
            Markup('<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>') % (
                c['code'], c['label'], tipos.get(c['tipo'], ''),
                (_("eti(): %s") % ', '.join("'%s'" % e for e in dict.fromkeys(e for _v, e in c['valores'] if e))
                 if c.get('campo_tipo') == 'ref_categoria' else
                 ', '.join("'%s'" % v for v, _e in c['valores'][:30]) + (' …' if len(c['valores']) > 30 else '')),
                texto_valor(c['valor']) if c['valor'] is not None else '')
            for c in catalogo)
        grupos = Markup('').join(
            Markup('<tr><td>%s</td><td>%s</td><td>%s</td></tr>') % (nombre, atributo, ', '.join(valores))
            for nombre, atributo, valores in self._grupos())
        portal = ', '.join("'%s' (%s)" % (c, l) for c, l in self._portal_opciones(systems))
        return Markup(
            '<h6>%s</h6><table class="table table-sm table-bordered"><thead><tr><th>%s</th><th>%s</th><th>%s</th>'
            '<th>%s</th><th>%s</th></tr></thead><tbody>%s</tbody></table>'
            '<h6>%s</h6><table class="table table-sm table-bordered"><thead><tr><th>%s</th><th>%s</th><th>%s</th>'
            '</tr></thead><tbody>%s</tbody></table><h6>%s</h6><p>%s</p>') % (
            _('Variables y campos'), _('Código'), _('Qué es'), _('Tipo'), _('Valores posibles'),
            _('Con el caso'), filas, _("Grupos de insumo: grupo('nombre', valor)"), _('Grupo'), _('Atributo'),
            _('Valores que tiene'), grupos or Markup('<tr><td colspan="3">%s</td></tr>') % _('No hay grupos.'),
            _("Elegido en el portal: portal('…')"), portal)

    @api.model
    def _casos_que_aplican(self, formula, sin_caso):
        Engine = self.env['safra.formula.engine']
        nombres = []
        for caso in formula._sistemas_que_la_usan()._origin.formula_case_ids - sin_caso._origin:
            estado = {}
            try:
                ctx = Engine._contexto(caso._linea_virtual(), estado)
                for var in Engine._variables_sistema(caso.system_id):
                    ctx[var.code] = Engine._evaluar_expresion(var.formula, ctx, estado, var.code)
                if Engine._evaluar_expresion(formula.condition, ctx, estado, _('Aplica si')):
                    nombres.append('«%s» (%s)' % (caso.name, caso.system_id.name))
            except ErrorFormula:
                continue
            if len(nombres) >= 4:
                break
        return nombres
