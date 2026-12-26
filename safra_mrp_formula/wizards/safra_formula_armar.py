# -*- coding: utf-8 -*-
"""Armar con listas: la fórmula se arma eligiendo en listas qué producto se lleva,
cuándo entra y cuánto se consume, sin escribir código. Odoo escribe la fórmula y la
prueba con un caso antes de pasarla."""
import ast
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..models.comun import normalizar

PRODUCTO_MODO = [
    ('fijo', 'Siempre el mismo producto'),
    ('grupo', 'El del grupo de insumo según lo elegido'),
    ('portal', 'El que eligió el cliente en el portal'),
    ('validacion', 'Ninguno: es una validación (deja la persiana en revisión)'),
    ('libre', 'Escrito a mano'),
]
OPERADORES = [
    ('es', 'es'),
    ('no_es', 'no es'),
    ('uno_de', 'es uno de'),
    ('ninguno_de', 'no es ninguno de'),
    ('si', 'sí'),
    ('no', 'no'),
    ('mayor', 'es mayor que'),
    ('mayor_igual', 'es mayor o igual a'),
    ('menor', 'es menor que'),
    ('menor_igual', 'es menor o igual a'),
]
SIGNOS = {'mayor': '>', 'mayor_igual': '>=', 'menor': '<', 'menor_igual': '<=', 'es': '==', 'no_es': '!='}
DE_AST = {ast.Eq: 'es', ast.NotEq: 'no_es', ast.In: 'uno_de', ast.NotIn: 'ninguno_de', ast.Gt: 'mayor',
          ast.GtE: 'mayor_igual', ast.Lt: 'menor', ast.LtE: 'menor_igual'}
AJUSTES = [('-', 'menos'), ('+', 'más'), ('*', 'por'), ('/', 'dividido por'), ('nada', 'sin ajuste')]
DE_AST_AJUSTE = {ast.Sub: '-', ast.Add: '+', ast.Mult: '*', ast.Div: '/'}
IDENTIFICADOR = re.compile(r'^[a-z_][a-z0-9_]*$')


def numero_texto(texto):
    """«2,5» o «2.5» → '2.5'; None si no es un número."""
    limpio = (texto or '').strip().replace(',', '.')
    try:
        valor = float(limpio)
    except ValueError:
        return None
    return str(int(valor)) if valor == int(valor) else repr(valor)


class SafraFormulaArmar(models.TransientModel):
    _name = 'safra.formula.armar'
    _description = 'Armar una fórmula de LdM con listas'

    formula_id = fields.Many2one('safra.formula', string='Fórmula', required=True, ondelete='cascade')
    sistema_ids = fields.Many2many('safra.system', string='Sistemas que la usan', compute='_compute_sistema_ids')
    case_id = fields.Many2one('safra.formula.case', string='Probar con el caso',
                              domain="[('system_id', 'in', sistema_ids)]",
                              help='Caso de prueba con el que se calcula el resultado de abajo.')
    # 1. Producto
    producto_modo = fields.Selection(PRODUCTO_MODO, string='Qué producto se lleva', required=True, default='fijo')
    product_id = fields.Many2one('product.product', string='Producto')
    grupo_id = fields.Many2one('safra.component.group', string='Grupo de insumo',
                               help='Grupo con un producto por cada valor (p. ej. un perfil por color coordinado).')
    grupo_segun = fields.Selection('_sel_texto', string='Según', default='color',
                                   help='Con qué valor de la persiana se busca el producto en el grupo.')
    grupo_valores = fields.Char(string='Valores del grupo', compute='_compute_grupo_valores')
    portal_campo = fields.Selection('_sel_portal', string='Campo del portal', default='tela')
    validation_message = fields.Char(string='Mensaje de la validación',
                                     help='Lo que ve ingeniería cuando la persiana queda en revisión.')
    product_expr_libre = fields.Char(string='Fórmula de producto (a mano)')
    # 2. Aplica si
    condicion_modo = fields.Selection([('siempre', 'Siempre'), ('lista', 'Solo si…'), ('libre', 'Escrita a mano')],
                                      string='Cuándo entra', required=True, default='siempre')
    unir = fields.Selection([('and', 'Se cumplen todas'), ('or', 'Se cumple al menos una')],
                            string='Condiciones', required=True, default='and')
    linea_ids = fields.One2many('safra.formula.armar.linea', 'wizard_id', string='Condiciones de la lista')
    condicion_libre = fields.Char(string='Aplica si (a mano)')
    # 3. Cantidad
    cant_modo = fields.Selection([('numero', 'Un número fijo'), ('medida', 'Una medida o variable, con ajuste'),
                                  ('libre', 'Escrita a mano')],
                                 string='Cuánto se consume', required=True, default='numero')
    cant_numero = fields.Float(string='Cantidad', digits=(12, 4), default=1.0)
    cant_base = fields.Selection('_sel_numeros', string='Medida', default='ancho')
    cant_op = fields.Selection(AJUSTES, string='Ajuste', default='nada')
    cant_ajuste = fields.Char(string='Valor del ajuste',
                              help='Un número (0.03 = 3 cm; los decimales con punto o coma) o una variable '
                                   '(desc_tubo).')
    cant_libre = fields.Char(string='Fórmula de cantidad (a mano)')
    corte_modo = fields.Selection(
        [('igual', 'Como está en la fórmula'), ('ninguno', 'No va a la orden de corte'),
         ('ancho', 'Un corte: el ancho de corte es la cantidad'),
         ('alto', 'Un corte: el alto de corte es la cantidad')],
        string='Orden de corte', required=True, default='igual')
    # Resultado
    condicion_txt = fields.Char(string='Aplica si', compute='_compute_textos')
    producto_txt = fields.Char(string='Fórmula de producto', compute='_compute_textos')
    cantidad_txt = fields.Char(string='Fórmula de cantidad', compute='_compute_textos')
    vista_previa = fields.Html(string='Resultado', compute='_compute_vista_previa', sanitize=False)

    # ------------------------------------------------------------------ listas
    @api.model
    def _catalogo_codigos(self):
        return self.env['safra.formula.ayudante']._catalogo()

    @api.model
    def _sel_texto(self):
        return [(c['code'], '%s · %s' % (c['code'], c['label'])) for c in self._catalogo_codigos()
                if c['tipo'] in ('texto', 'otro')]

    @api.model
    def _sel_numeros(self):
        return [(c['code'], '%s · %s' % (c['code'], c['label'])) for c in self._catalogo_codigos()
                if c['tipo'] == 'num']

    @api.model
    def _sel_portal(self):
        return [(c, '%s · %s' % (c, l)) for c, l in self.env['safra.formula.ayudante']._portal_opciones()]

    @api.depends('formula_id')
    def _compute_sistema_ids(self):
        for wiz in self:
            wiz.sistema_ids = wiz.formula_id._sistemas_que_la_usan() if wiz.formula_id.field_id else False

    @api.depends('grupo_id')
    def _compute_grupo_valores(self):
        for wiz in self:
            grupo = wiz.grupo_id
            wiz.grupo_valores = ('%s: %s' % (grupo.attribute or _('Valor'), ', '.join(grupo.line_ids.mapped('value'))
                                             or _('sin productos todavía'))) if grupo else False

    # ------------------------------------------------------------------ armar el texto
    def _condicion(self):
        self.ensure_one()
        if self.condicion_modo == 'siempre':
            return ''
        if self.condicion_modo == 'libre':
            return (self.condicion_libre or '').strip()
        catalogo = {c['code']: c for c in self._catalogo_codigos()}
        partes = [p for p in (linea._texto(catalogo) for linea in self.linea_ids) if p]
        return (' %s ' % self.unir).join(partes)

    def _producto(self):
        self.ensure_one()
        if self.producto_modo == 'grupo':
            if not self.grupo_id:
                return ''
            return 'grupo(%r, %s)' % (self.grupo_id.name, self.grupo_segun or 'color')
        if self.producto_modo == 'portal':
            return 'portal(%r)' % (self.portal_campo or 'tela')
        if self.producto_modo == 'libre':
            return (self.product_expr_libre or '').strip()
        return ''

    def _cantidad(self):
        self.ensure_one()
        if self.cant_modo == 'numero':
            return numero_texto(str(self.cant_numero)) or '0'
        if self.cant_modo == 'libre':
            return (self.cant_libre or '').strip()
        base = self.cant_base or 'ancho'
        if self.cant_op in (False, 'nada') or not (self.cant_ajuste or '').strip():
            return base
        ajuste = numero_texto(self.cant_ajuste) or self.cant_ajuste.strip()
        if self.cant_op == '*' and ajuste.startswith('-'):
            ajuste = '(%s)' % ajuste
        return '%s %s %s' % (base, self.cant_op, ajuste)

    @api.depends('condicion_modo', 'unir', 'linea_ids', 'linea_ids.variable', 'linea_ids.operador',
                 'linea_ids.valor', 'condicion_libre', 'producto_modo', 'grupo_id', 'grupo_segun', 'portal_campo',
                 'product_expr_libre', 'cant_modo', 'cant_numero', 'cant_base', 'cant_op', 'cant_ajuste',
                 'cant_libre')
    def _compute_textos(self):
        for wiz in self:
            wiz.condicion_txt = wiz._condicion() or _('(siempre)')
            wiz.producto_txt = (wiz.product_id.display_name or '') if wiz.producto_modo == 'fijo' else \
                (_('(sin producto: validación)') if wiz.producto_modo == 'validacion' else wiz._producto())
            wiz.cantidad_txt = _('(no aplica)') if wiz.producto_modo == 'validacion' else wiz._cantidad()

    def _cambios(self):
        """Valores que se pasan a la fórmula."""
        self.ensure_one()
        formula = self.formula_id
        vals = {'condition': self._condicion() or False}
        if self.producto_modo == 'fijo':
            vals.update(product_type='fijo', product_id=self.product_id.id or False)
        elif self.producto_modo == 'validacion':
            vals.update(product_type='validacion', validation_message=self.validation_message or False)
        else:
            tipo = {'grupo': 'grupo', 'portal': 'portal'}.get(self.producto_modo)
            if not tipo:
                tipo = formula.product_type if formula.product_type in ('grupo', 'portal', 'formula') else 'formula'
            vals.update(product_type=tipo, product_expr=self._producto() or False)
        if self.producto_modo != 'validacion':
            vals['qty_expr'] = self._cantidad() or '1'
            cantidad = vals['qty_expr']
            if self.corte_modo == 'ninguno':
                vals.update(cut_qty_expr=False, cut_width_expr=False, cut_height_expr=False)
            elif self.corte_modo == 'ancho':
                vals.update(cut_qty_expr='1', cut_width_expr=cantidad)
            elif self.corte_modo == 'alto':
                vals.update(cut_qty_expr='1', cut_height_expr=cantidad)
        return vals

    @api.depends('case_id', 'formula_id', 'condicion_txt', 'producto_txt', 'cantidad_txt', 'product_id',
                 'validation_message', 'corte_modo')
    def _compute_vista_previa(self):
        Ayudante = self.env['safra.formula.ayudante']
        for wiz in self:
            if not wiz.formula_id:
                wiz.vista_previa = False
                continue
            memoria = Ayudante._formula_en_memoria(wiz.formula_id, wiz._cambios())
            caso = wiz.case_id._origin or Ayudante._caso_por_defecto(memoria)
            try:
                wiz.vista_previa = Ayudante._html_prueba(memoria, caso)
            except Exception as e:  # noqa: BLE001 — la vista previa nunca debe impedir armar
                wiz.vista_previa = _('No se pudo calcular el resultado: %s') % e

    # ------------------------------------------------------------------ leer la fórmula
    def _cargar_desde_formula(self):
        """Llena las listas con lo que la fórmula ya tiene. Lo que no cabe en las
        listas queda «escrito a mano», tal cual."""
        self.ensure_one()
        formula = self.formula_id
        catalogo = {c['code']: c for c in self._catalogo_codigos()}
        vals = {'case_id': (formula.preview_case_id or self.env['safra.formula.ayudante']._caso_por_defecto(
            formula)).id}
        vals.update(self._leer_producto(formula))
        vals.update(self._leer_condicion(formula.condition, catalogo))
        vals.update(self._leer_cantidad(formula.qty_expr, catalogo))
        self.write(vals)

    def _leer_producto(self, formula):
        tipo, expr = formula.product_type, (formula.product_expr or '').strip()
        if tipo == 'fijo':
            return {'producto_modo': 'fijo', 'product_id': formula.product_id.id}
        if tipo == 'validacion':
            return {'producto_modo': 'validacion', 'validation_message': formula.validation_message}
        m = re.match(r'''^grupo\(\s*(['"])(.+?)\1\s*,\s*([a-z_][a-z0-9_]*)\s*\)$''', expr)
        if m:
            grupo = self.env['safra.component.group']._buscar(m.group(2))
            if grupo and m.group(3) in dict(self._sel_texto()):
                return {'producto_modo': 'grupo', 'grupo_id': grupo.id, 'grupo_segun': m.group(3)}
        m = re.match(r'''^portal\(\s*(['"])(.+?)\1\s*\)$''', expr)
        if m and m.group(2) in dict(self._sel_portal()):
            return {'producto_modo': 'portal', 'portal_campo': m.group(2)}
        return {'producto_modo': 'libre', 'product_expr_libre': expr}

    def _leer_condicion(self, condicion, catalogo):
        condicion = (condicion or '').strip()
        if not condicion:
            return {'condicion_modo': 'siempre'}
        libre = {'condicion_modo': 'libre', 'condicion_libre': condicion}
        try:
            cuerpo = ast.parse(condicion, mode='eval').body
        except SyntaxError:
            return libre
        unir, partes = 'and', [cuerpo]
        if isinstance(cuerpo, ast.BoolOp):
            unir, partes = ('and' if isinstance(cuerpo.op, ast.And) else 'or'), cuerpo.values
        lineas = []
        for parte in partes:
            linea = self._leer_parte(parte, catalogo)
            if not linea:
                return libre
            lineas.append(linea)
        return {'condicion_modo': 'lista', 'unir': unir,
                'linea_ids': [(5, 0, 0)] + [(0, 0, dict(l, sequence=i)) for i, l in enumerate(lineas)]}

    @api.model
    def _leer_parte(self, nodo, catalogo):
        if isinstance(nodo, ast.Name) and nodo.id in catalogo:
            return {'variable': nodo.id, 'operador': 'si'}
        if isinstance(nodo, ast.UnaryOp) and isinstance(nodo.op, ast.Not) and isinstance(nodo.operand, ast.Name) \
                and nodo.operand.id in catalogo:
            return {'variable': nodo.operand.id, 'operador': 'no'}
        if not (isinstance(nodo, ast.Compare) and len(nodo.ops) == 1 and isinstance(nodo.left, ast.Name)
                and nodo.left.id in catalogo and type(nodo.ops[0]) in DE_AST):
            return None
        comp = nodo.comparators[0]
        if isinstance(comp, ast.Constant) and not isinstance(comp.value, bool):
            valores = [comp.value]
        elif isinstance(comp, (ast.Tuple, ast.List, ast.Set)) and all(
                isinstance(e, ast.Constant) for e in comp.elts):
            valores = [e.value for e in comp.elts]
        else:
            return None
        return {'variable': nodo.left.id, 'operador': DE_AST[type(nodo.ops[0])],
                'valor': ', '.join(str(v) for v in valores)}

    def _leer_cantidad(self, cantidad, catalogo):
        cantidad = (cantidad or '').strip() or '1'
        libre = {'cant_modo': 'libre', 'cant_libre': cantidad}
        try:
            cuerpo = ast.parse(cantidad, mode='eval').body
        except SyntaxError:
            return libre
        numeros = dict(self._sel_numeros())
        if isinstance(cuerpo, ast.Constant) and isinstance(cuerpo.value, (int, float)) \
                and not isinstance(cuerpo.value, bool):
            return {'cant_modo': 'numero', 'cant_numero': cuerpo.value}
        if isinstance(cuerpo, ast.Name) and cuerpo.id in numeros:
            return {'cant_modo': 'medida', 'cant_base': cuerpo.id, 'cant_op': 'nada'}
        if isinstance(cuerpo, ast.BinOp) and isinstance(cuerpo.left, ast.Name) and cuerpo.left.id in numeros \
                and type(cuerpo.op) in DE_AST_AJUSTE:
            derecha = cuerpo.right
            if isinstance(derecha, ast.Constant) and isinstance(derecha.value, (int, float)):
                ajuste = numero_texto(str(derecha.value))
            elif isinstance(derecha, ast.Name):
                ajuste = derecha.id
            else:
                return libre
            return {'cant_modo': 'medida', 'cant_base': cuerpo.left.id, 'cant_op': DE_AST_AJUSTE[type(cuerpo.op)],
                    'cant_ajuste': ajuste}
        return libre

    # ------------------------------------------------------------------ acciones
    def _abrir(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form',
                'target': 'new', 'name': _('Armar con listas · %s') % self.formula_id.code}

    def action_aplicar(self):
        self.ensure_one()
        if self.producto_modo == 'fijo' and not self.product_id:
            raise UserError(_('Elija el producto.'))
        if self.producto_modo == 'grupo' and not self.grupo_id:
            raise UserError(_('Elija el grupo de insumo.'))
        if self.producto_modo == 'validacion' and not (self.validation_message or '').strip():
            raise UserError(_('Escriba el mensaje de la validación.'))
        if self.producto_modo == 'validacion' and self.condicion_modo == 'siempre':
            raise UserError(_('Una validación necesita «Cuándo entra»: la condición en la que la persiana queda en '
                              'revisión.'))
        for linea in self.linea_ids:
            linea._validar()
        try:
            self.formula_id.write(self._cambios())
        except ValidationError as e:
            raise UserError(_('La fórmula no se pudo guardar:\n\n%s') % e.args[0]) from e
        return {'type': 'ir.actions.act_window_close'}


class SafraFormulaArmarLinea(models.TransientModel):
    _name = 'safra.formula.armar.linea'
    _description = 'Condición de «Aplica si» armada con listas'
    _order = 'sequence, id'

    wizard_id = fields.Many2one('safra.formula.armar', required=True, ondelete='cascade')
    sequence = fields.Integer(default=10)
    variable = fields.Selection('_sel_variables', string='Dato', required=True)
    operador = fields.Selection(OPERADORES, string='Condición', required=True, default='es')
    valor = fields.Char(string='Valor', help='Para «es uno de», separe los valores con coma.')
    ayuda = fields.Char(string='Valores posibles', compute='_compute_ayuda')

    @api.model
    def _sel_variables(self):
        return [(c['code'], '%s · %s' % (c['code'], c['label']))
                for c in self.env['safra.formula.ayudante']._catalogo()]

    def _dato(self, catalogo=None):
        catalogo = catalogo or {c['code']: c for c in self.env['safra.formula.ayudante']._catalogo()}
        return catalogo.get(self.variable) or {}

    @api.depends('variable')
    def _compute_ayuda(self):
        catalogo = {c['code']: c for c in self.env['safra.formula.ayudante']._catalogo()} if self else {}
        for linea in self:
            dato = catalogo.get(linea.variable) or {}
            if dato.get('tipo') == 'bool':
                linea.ayuda = _('Elija «sí» o «no»; no lleva valor.')
            elif dato.get('tipo') == 'num':
                linea.ayuda = _('Un número; decimales con punto o coma (0.03 = 3 cm).')
            elif dato.get('valores'):
                valores = [v if v == e else '%s (%s)' % (v, e) for v, e in dato['valores'][:20]]
                linea.ayuda = ', '.join(valores) + (' …' if len(dato['valores']) > 20 else '')
            else:
                linea.ayuda = _('Texto, tal como lo guarda el portal.') if dato else False

    @api.onchange('variable')
    def _onchange_variable(self):
        tipo = self._dato().get('tipo')
        if tipo == 'bool' and self.operador not in ('si', 'no'):
            self.operador = 'si'
        elif tipo == 'num' and self.operador not in ('mayor', 'mayor_igual', 'menor', 'menor_igual', 'es', 'no_es'):
            self.operador = 'mayor'
        elif tipo in ('texto', 'otro') and self.operador in ('si', 'no', 'mayor', 'mayor_igual', 'menor',
                                                              'menor_igual'):
            self.operador = 'es'

    def _valores(self, dato):
        """Los valores escritos, cada uno con el valor exacto de la lista si coincide
        sin importar mayúsculas ni tildes (o con su etiqueta)."""
        texto = self.valor or ''
        partes = [p.strip().strip('\'"') for p in re.split(r'[;,\n]' if self.operador in ('uno_de', 'ninguno_de')
                                                            else r'\n', texto) if p.strip()]
        exactos = {}
        for valor, etiqueta in dato.get('valores') or []:
            exactos.setdefault(normalizar(valor), valor)
            exactos.setdefault(normalizar(etiqueta), valor)
        return [exactos.get(normalizar(p), p) for p in partes]

    def _literal(self, valor, dato):
        if dato.get('tipo') == 'num':
            return numero_texto(valor) or valor
        return repr(str(valor))

    def _texto(self, catalogo):
        self.ensure_one()
        dato = catalogo.get(self.variable) or {}
        var = self.variable
        if not var:
            return ''
        if self.operador == 'si':
            return var
        if self.operador == 'no':
            return 'not %s' % var
        valores = self._valores(dato)
        if not valores:
            return ''
        if self.operador in ('uno_de', 'ninguno_de'):
            lista = ', '.join(self._literal(v, dato) for v in valores)
            if len(valores) == 1:
                lista += ','
            return '%s %s (%s)' % (var, 'in' if self.operador == 'uno_de' else 'not in', lista)
        return '%s %s %s' % (var, SIGNOS[self.operador], self._literal(valores[0], dato))

    def _validar(self):
        self.ensure_one()
        dato = self._dato()
        if self.operador not in ('si', 'no') and not (self.valor or '').strip():
            raise UserError(_('Falta el valor en la condición de «%s».') % self.variable)
        if dato.get('tipo') == 'num' and self.operador not in ('si', 'no'):
            for valor in self._valores(dato):
                if numero_texto(valor) is None:
                    raise UserError(_('%(v)s es un número: «%(x)s» no lo es.') % {'v': self.variable, 'x': valor})
