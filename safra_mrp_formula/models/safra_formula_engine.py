# -*- coding: utf-8 -*-
import math

from markupsafe import Markup

from odoo import _, api, fields, models

from odoo.addons.website_quotes_safra.models.safra_panel import _par_hacia_arriba, evaluar_formula
from odoo.addons.website_quotes_safra.models.safra_quote import COORDINADO_SELECTION, ORIENTATION_SELECTION

from .comun import ErrorFormula, error_sintaxis, explicar_error, explicar_no_numero, normalizar

# portal('…'): alias de las telas elegidas → columna de la persiana con el color de la tela.
TELAS_PORTAL = {
    'tela': 'color_id', 'tela1': 'color_id', 'tela_1': 'color_id',
    'tela2': 'color_id_2', 'tela_2': 'color_id_2',
    'tela3': 'color_id_3', 'tela_3': 'color_id_3',
}
# «deluxe nuevo» antes que «deluxe»: el Deluxe Nuevo lleva platina de peso y su propia tapa.
TIPOS_PERFIL = (('cuadrad', 'Cuadrado'), ('lujo', 'Lujo'), ('deluxe nuevo', 'Deluxe Nuevo'), ('deluxe', 'Deluxe'),
                ('plus', 'Plus'),
                ('estandar', 'Estándar'), ('economico', 'Estándar'))


class SafraFormulaEngine(models.AbstractModel):
    """Motor de las fórmulas de LdM: arma las variables de la persiana, resuelve qué
    fórmulas aplican al sistema y calcula producto, cantidad y cortes. Lo usan el
    simulador, la prueba al guardar, la generación de la LdM y la orden de fabricación."""
    _name = 'safra.formula.engine'
    _description = 'Motor de fórmulas de LdM Safra'

    # ------------------------------------------------------------------ resolución
    @api.model
    def _variables_sistema(self, system):
        """Variables del sistema en orden de secuencia: la específica del sistema
        reemplaza a la global del mismo código."""
        Var = self.env['safra.formula.variable'].sudo()
        por_codigo = {}
        for var in Var.search([('active', '=', True)], order='sequence, id'):
            dato = por_codigo.setdefault(var.code, {})
            if var.scope == 'especifica':
                if system in var.system_ids:
                    dato.setdefault('especifica', var)
            else:
                dato.setdefault('global', var)
        elegidas = [d.get('especifica') or d.get('global') for d in por_codigo.values()]
        return sorted((v for v in elegidas if v), key=lambda v: (v.sequence, v.id))

    @api.model
    def _formulas_sistema(self, system, fecha=None, motivos=None):
        """Fórmulas que entran para el sistema, campo por campo, con la regla de
        resolución: el campo debe estar en la matriz del sistema; si hay específicas
        que reemplazan, solo esas; si no, las globales (menos las que lo exceptúan);
        y a eso se suman las específicas que adicionan. `motivos` (lista) recibe las
        que no entran y por qué."""
        fecha = fecha or fields.Date.context_today(self)
        Formula = self.env['safra.formula'].sudo()
        todas = Formula.search([('active', '=', True)]).filtered(lambda f: f._vigente(fecha))
        campos = system.formula_field_ids.filtered('active').sorted(lambda c: (c.sequence, c.id))
        res = Formula
        for campo in campos:
            del_campo = todas.filtered(lambda f: f.field_id == campo)
            reemplaza = del_campo.filtered(lambda f: f.scope == 'reemplaza' and system in f.system_ids)
            globales = del_campo.filtered(lambda f: f.scope == 'global' or (
                f.scope == 'excepcion' and system not in f.system_ids))
            if reemplaza:
                base = reemplaza
                if motivos is not None:
                    motivos += [(f, _('Reemplazada por la fórmula específica del sistema')) for f in globales]
            else:
                base = globales
            if motivos is not None:
                motivos += [(f, _('El sistema está en la excepción')) for f in del_campo.filtered(
                    lambda f: f.scope == 'excepcion' and system in f.system_ids)]
            base |= del_campo.filtered(lambda f: f.scope == 'adiciona' and system in f.system_ids)
            res |= base.sorted(lambda f: (f.sequence, f.id))
        if motivos is not None:
            sin_campo = todas.filtered(lambda f: f.field_id not in campos and (
                f.scope in ('global', 'excepcion') or system in f.system_ids))
            motivos += [(f, _('El sistema no usa el campo %s') % f.field_id.code) for f in sin_campo]
        return res

    # ------------------------------------------------------------------ contexto
    @api.model
    def _contexto(self, linea, estado):
        """Variables de la persiana: las mismas de Validaciones más las del documento
        de LdM (color coordinado, tipo de perfil, motorizado…) y las funciones."""
        ctx = linea._contexto_reglas(1, [], {})
        ctx.pop('_sin_digitar', None)
        atributos = linea.attribute_values or {}
        coordinado = linea._valor_formulario('coordinado')
        ctx.update({
            'color': dict(COORDINADO_SELECTION).get(coordinado, coordinado or ''),
            'perfil': self._tipo_perfil(linea),
            # 2 en 1: perfil de la segunda persiana (campo «Perfilería Persiana Enrollable»).
            'perfil_2': self._tipo_perfil(linea, campos=('perfileria2',)),
            'cabezal': (linea._cabezal_elegido()[1] or '') if linea.system_id else '',
            'motorizado': bool(linea._con_motor()),
            'accionamiento': _('Motor') if linea._con_motor() else _('Manual cadena'),
            'extra_cadena': bool(linea.extra_chain) or normalizar(atributos.get('extra_cadena')) in ('1', 'si', 'true'),
            'riel_dividido': normalizar(atributos.get('riel_dividido')) in ('1', 'si', 'true'),
            'lado_mando': linea.mando_position or '',
            'enrolle': dict(ORIENTATION_SELECTION).get(linea.orientation, linea.orientation or ''),
            'adc': linea.color_id.product_tmpl_id.safra_adc or 0.0,
            'adc_2': linea.color_id_2.product_tmpl_id.safra_adc or 0.0,
        })
        ctx.update(self._funciones(linea, estado))
        return ctx

    @api.model
    def _tipo_perfil(self, linea, campos=('perfil', 'perfil_sheer')):
        """Tipo de perfil elegido (Estándar, Cuadrado, Lujo, Plus, Deluxe, Deluxe Nuevo) a partir del
        producto del campo Perfil (o Perfil Sheer) del portal."""
        for codigo in campos:
            valor = linea._valor_formulario(codigo)
            if not valor:
                continue
            producto = self._producto_de_valor(valor)
            nombre = normalizar(producto.name if producto else valor)
            for clave, tipo in TIPOS_PERFIL:
                if clave in nombre:
                    return tipo
            return producto.name if producto else valor
        return ''

    @api.model
    def _producto_de_valor(self, valor):
        """Producto de un valor guardado por el portal: línea de Referencias ('ref-<id>'
        o su código) o código de producto."""
        valor = str(valor or '').strip()
        if not valor or valor in ('0', 'sin'):
            return self.env['product.product']
        linea = self.env['safra.fabric.color'].sudo()._linea_desde_valor(valor)
        producto = linea.product_tmpl_id.product_variant_id if linea else self.env['product.product']
        if not producto:
            producto = self.env['product.product'].sudo().search([('default_code', '=', valor)], limit=1)
        return producto

    @api.model
    def _funciones(self, linea, estado):
        Product = self.env['product.product'].sudo()
        Group = self.env['safra.component.group']
        Table = self.env['safra.range.table']

        def fallar(mensaje):
            estado['error'] = mensaje
            raise ErrorFormula(mensaje)

        def producto(codigo):
            codigo = str(codigo or '').strip()
            prod = Product.search([('default_code', '=', codigo)], limit=1) if codigo else Product
            if not prod:
                fallar(_('No existe el producto %s.') % (codigo or _('(vacío)')))
            return prod

        def grupo(nombre, valor):
            try:
                return Group._producto_para(nombre, valor)
            except ErrorFormula as e:
                fallar(str(e))

        def tabla(nombre, alto=None, ancho=None):
            try:
                return Table._valor(nombre, alto=alto, ancho=ancho)
            except ErrorFormula as e:
                fallar(str(e))

        def portal(campo):
            prod = self._producto_portal(linea, campo)
            if not prod:
                clave = normalizar(campo).replace(' ', '_')
                elegida = linea[TELAS_PORTAL[clave]] if clave in TELAS_PORTAL else False
                if elegida:
                    fallar(_('La tela «%(t)s» (%(c)s) no tiene producto en el maestro de telas.') % {
                        't': elegida.display_name, 'c': campo})
                fallar(_('En el portal no se eligió «%s» o no tiene producto en el maestro.') % campo)
            return prod

        def eti(campo, *etiquetas):
            # Hallazgos R-034, R-041 y R-046: varias líneas de Referencias con la misma etiqueta, o una
            # línea «No» sin producto; la fórmula pregunta por la etiqueta, como «eti:» en «Se activa con».
            texto = self._etiqueta_portal(linea, campo)
            if etiquetas:
                return normalizar(texto) in {normalizar(e) for e in etiquetas}
            return texto

        return {
            'producto': producto, 'grupo': grupo, 'tabla': tabla, 'portal': portal, 'eti': eti,
            'par_superior': _par_hacia_arriba, 'ceil': math.ceil, 'floor': math.floor,
            'round': round, 'min': min, 'max': max, 'abs': abs,
        }

    @api.model
    def _etiqueta_portal(self, linea, campo):
        """Etiqueta de lo elegido en un campo del cotizador, como la ve el portal ('Si',
        'Cenefa PVC Clásica', 'Riel Velcrado'…). Vacía si no se eligió nada."""
        clave = normalizar(campo).replace(' ', '_')
        valor = linea._valor_formulario(clave)
        field = self.env['safra.field'].sudo().search([('code', '=', clave)], limit=1)
        if not (valor and field):
            return ''
        return (linea._etiqueta_y_ref(field, valor, linea.system_id.sudo().mapping_ids)[0] or '').strip()

    @api.model
    def _producto_portal(self, linea, campo):
        clave = normalizar(campo).replace(' ', '_')
        Product = self.env['product.product']
        if clave in TELAS_PORTAL:
            return linea[TELAS_PORTAL[clave]].product_tmpl_id.product_variant_id
        if clave in ('tela4', 'tela_4', 'tela5', 'tela_5'):
            try:
                color = self.env['safra.fabric.color'].sudo().browse(
                    int((linea.attribute_values or {}).get('color_id_%s' % clave[-1]) or 0)).exists()
            except (TypeError, ValueError):
                color = self.env['safra.fabric.color']
            return color.product_tmpl_id.product_variant_id
        if clave == 'motor':
            return self._producto_de_valor(linea.motor) if linea._con_motor() else Product
        return self._producto_de_valor(linea._valor_formulario(campo))

    # ------------------------------------------------------------------ evaluación
    @api.model
    def _evaluar_expresion(self, codigo, ctx, estado, que):
        estado['error'] = False
        try:
            valor, _local = evaluar_formula(codigo, ctx)
            return valor
        except Exception as e:  # noqa: BLE001 — se informa a ingeniería con el mensaje
            if estado.get('error'):
                raise ErrorFormula('%s: %s' % (que, estado['error'])) from None
            sintaxis = error_sintaxis(codigo)
            if sintaxis:
                raise ErrorFormula('%s: %s' % (que, sintaxis)) from None
            origen = e.__context__ if isinstance(e, ValueError) and e.__context__ else e
            nombres = [k for k, v in ctx.items() if not callable(v)]
            raise ErrorFormula('%s: %s' % (que, explicar_error(codigo, origen, nombres))) from None

    @api.model
    def _numero(self, codigo, ctx, estado, que, defecto=0.0):
        if not (codigo or '').strip():
            return defecto
        valor = self._evaluar_expresion(codigo, ctx, estado, que)
        if isinstance(valor, bool) or not isinstance(valor, (int, float)):
            raise ErrorFormula('%s: %s' % (que, explicar_no_numero(valor)))
        return float(valor)

    @api.model
    def _redondear(self, valor, formula):
        if formula.rounding == 'arriba':
            return float(math.ceil(round(valor, 9)))
        if formula.rounding == 'par':
            return float(_par_hacia_arriba(valor))
        if formula.rounding == 'decimales':
            return round(valor, max(formula.rounding_digits, 0))
        return valor

    @api.model
    def _evaluar_formula(self, formula, ctx, estado):
        """Una fórmula: None si no aplica; si aplica, el componente."""
        if (formula.condition or '').strip():
            if not self._evaluar_expresion(formula.condition, ctx, estado, _('Aplica si')):
                return None
        if formula.product_type == 'validacion':
            raise ErrorFormula(formula.validation_message or formula.name)
        if formula.product_type == 'fijo':
            producto = formula.product_id
        else:
            valor = self._evaluar_expresion(formula.product_expr, ctx, estado, _('Producto'))
            producto = self._a_producto(valor)
        if not producto:
            raise ErrorFormula(_('Producto: la fórmula no devolvió un producto.'))
        cantidad = self._redondear(self._numero(formula.qty_expr, ctx, estado, _('Cantidad'), 1.0), formula)
        uom = producto.uom_id
        if formula.uom_id and formula.uom_id != uom:
            if not formula.uom_id._has_common_reference(uom):
                raise ErrorFormula(_('Unidad: %(f)s no se puede convertir a %(p)s, la unidad de %(prod)s.') % {
                    'f': formula.uom_id.name, 'p': uom.name, 'prod': producto.display_name})
            cantidad = formula.uom_id._compute_quantity(cantidad, uom, round=False)
        return {
            'formula': formula, 'campo': formula.field_id, 'producto': producto, 'cantidad': cantidad, 'uom': uom,
            'cortes': int(round(self._numero(formula.cut_qty_expr, ctx, estado, _('Cortes'), 0.0))),
            'ancho': round(self._numero(formula.cut_width_expr, ctx, estado, _('Ancho de corte')), 3),
            'alto': round(self._numero(formula.cut_height_expr, ctx, estado, _('Alto de corte')), 3),
            'ancho_estampado': round(self._numero(formula.print_width_expr, ctx, estado, _('Ancho estampado')), 3),
            'alto_estampado': round(self._numero(formula.print_height_expr, ctx, estado, _('Alto estampado')), 3),
            'nota': formula.plant_note or '',
        }

    @api.model
    def _a_producto(self, valor):
        if isinstance(valor, models.BaseModel):
            if valor._name == 'product.template':
                return valor.product_variant_id
            if valor._name == 'product.product':
                return valor[:1]
            if valor._name == 'safra.fabric.color':
                return valor.product_tmpl_id.product_variant_id
            return self.env['product.product']
        if isinstance(valor, str) and valor.strip():
            prod = self.env['product.product'].sudo().search([('default_code', '=', valor.strip())], limit=1)
            if not prod:
                raise ErrorFormula(_('Producto: no existe el producto %s.') % valor)
            return prod
        return self.env['product.product']

    @api.model
    def _explotar_kit(self, componente):
        """Si el producto es un kit (LdM tipo Kit, p. ej. I2000…), sus componentes."""
        producto = componente['producto']
        bom = self.env['mrp.bom'].sudo()._bom_find(producto, bom_type='phantom').get(producto)
        if not bom:
            return [componente]
        _boms, lineas = bom.explode(producto, componente['cantidad'])
        res = []
        for linea, datos in lineas:
            if linea.product_id.type != 'consu':
                continue
            cantidad = linea.product_uom_id._compute_quantity(datos['qty'], linea.product_id.uom_id, round=False)
            res.append(dict(componente, producto=linea.product_id, cantidad=cantidad, uom=linea.product_id.uom_id,
                            cortes=0, ancho=0.0, alto=0.0, ancho_estampado=0.0, alto_estampado=0.0,
                            kit=producto))
        return res

    @api.model
    def _calcular(self, linea, system=None, fecha=None, formulas=None, detalle=False):
        """Calcula los componentes de una persiana (real o en memoria).

        Devuelve {'variables': [(código, valor)], 'componentes': [dict], 'no_aplican':
        [(fórmula, motivo)], 'errores': [texto]}. Las cantidades son por unidad fabricada.
        """
        system = system or linea.system_id
        fecha = fecha or fields.Date.context_today(self)
        res = {'variables': [], 'componentes': [], 'no_aplican': [], 'errores': []}
        estado = {}
        try:
            ctx = self._contexto(linea, estado)
        except Exception as e:  # noqa: BLE001 — datos de la persiana incompletos
            res['errores'].append(_('No se pudieron leer los datos de la persiana: %s') % e)
            return res
        for var in self._variables_sistema(system):
            try:
                ctx[var.code] = self._evaluar_expresion(var.formula, ctx, estado, _('Variable %s') % var.code)
                res['variables'].append((var.code, ctx[var.code]))
            except ErrorFormula as e:
                res['errores'].append(str(e))
        motivos = [] if detalle else None
        if formulas is None:
            formulas = self._formulas_sistema(system, fecha, motivos=motivos)
        for formula in formulas:
            try:
                componente = self._evaluar_formula(formula, ctx, estado)
            except ErrorFormula as e:
                res['errores'].append('%s · %s (%s): %s' % (formula.field_id.name, formula.name, formula.code, e))
                continue
            if componente is None:
                res['no_aplican'].append((formula, _('«Aplica si» es falso: %s') % formula.condition))
                continue
            if componente['cantidad'] <= 0:
                res['no_aplican'].append((formula, _('La cantidad dio %s') % componente['cantidad']))
                continue
            res['componentes'] += self._explotar_kit(componente)
        if motivos:
            res['no_aplican'] += motivos
        return res

    # ------------------------------------------------------------------ ayuda
    @api.model
    def _ayuda_html(self):
        variables = self.env['safra.formula.variable'].sudo().search([('active', '=', True)])
        return Markup(self.env['ir.qweb']._render('safra_mrp_formula.ayuda_formulas_ldm', {
            'variables': variables,
            'valores': self.env['safra.ayuda.formulas'].sudo()._valores_campos(),
        }))
