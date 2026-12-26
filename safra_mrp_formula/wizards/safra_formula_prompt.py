# -*- coding: utf-8 -*-
"""Escribir con IA: Odoo arma la instrucción (prompt) con todo lo que la fórmula puede
usar —variables con los valores de un caso real, grupos con sus valores, campos del
cotizador, ejemplos que ya funcionan— para pegarla en la IA que use Safra. Luego lee
la respuesta, la prueba con los casos y, si algo falla, arma el pedido de corrección.
Odoo no llama a ninguna IA."""
import re
import textwrap

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..models.comun import error_sintaxis, normalizar
from ..models.safra_formula import ALCANCE, REDONDEO, TIPO_PRODUCTO
from ..models.safra_formula_ayudante import texto_valor

MAX_OPCIONES = 30
MAX_PRODUCTOS = 80
MAX_POR_PALABRA = 20

# Encabezados de la respuesta, del más largo al más corto (en mayúsculas).
ENCABEZADOS = [
    (r'F[OÓ]RMULA DE CANTIDAD', 'cantidad'), (r'CANTIDAD DE CORTES', 'cortes'), (r'TIPO DE PRODUCTO', 'tipo'),
    (r'F[OÓ]RMULA DE PRODUCTO', 'producto'), (r'ANCHO DE CORTE', 'ancho_corte'), (r'ALTO DE CORTE', 'alto_corte'),
    (r'APLICA SI', 'aplica'), (r'CONDICI[OÓ]N', 'aplica'), (r'PRODUCTO', 'producto'), (r'MENSAJE', 'producto'),
    (r'CANTIDAD', 'cantidad'), (r'UNIDAD', 'unidad'), (r'REDONDEO', 'redondeo'), (r'CORTES', 'cortes'),
    (r'PRUEBAS?', 'prueba'), (r'PREGUNTAS?', 'preguntas'), (r'AVISOS?', 'preguntas'),
]
_ENCABEZADO = re.compile(r'^[\s#>*_`]*(?:\d+[.)]\s*)?[*_`]*(%s)[\s*_`]*:[\s*_`]*(.*)$'
                         % '|'.join(p for p, _c in ENCABEZADOS), re.IGNORECASE)
VACIOS = {'', 'siempre', 'ninguno', 'ninguna', 'no aplica', 'vacio', '(vacio)', '-', 'n/a', 'na', 'no', 'sin cortes',
          'no va a corte', 'nada', '(ninguno)', '(siempre)', 'la del producto', 'la misma del producto'}
SIN_CAMBIO = {'sin cambios', '(sin cambios)', 'sin cambio', 'igual', '(igual)', 'no cambia', 'la misma', 'igual que antes'}
TIPOS_RESPUESTA = [('fijo', 'fijo'), ('grupo', 'grupo'), ('elegido', 'portal'), ('portal', 'portal'),
                   ('formula', 'formula'), ('validacion', 'validacion')]
UNIDADES = {'m': 'uom.product_uom_meter', 'metro': 'uom.product_uom_meter', 'metros': 'uom.product_uom_meter',
            'mt': 'uom.product_uom_meter', 'mts': 'uom.product_uom_meter', 'cm': 'uom.product_uom_cm',
            'centimetro': 'uom.product_uom_cm', 'centimetros': 'uom.product_uom_cm',
            'mm': 'uom.product_uom_millimeter', 'milimetros': 'uom.product_uom_millimeter',
            'unidad': 'uom.product_uom_unit', 'unidades': 'uom.product_uom_unit', 'und': 'uom.product_uom_unit',
            'un': 'uom.product_uom_unit', 'units': 'uom.product_uom_unit'}
CODIGO_PRODUCTO = re.compile(r'\b([A-Z]\d{6,})\b')


class SafraFormulaPrompt(models.TransientModel):
    _name = 'safra.formula.prompt'
    _description = 'Escribir una fórmula de LdM con IA'

    formula_id = fields.Many2one('safra.formula', string='Fórmula', required=True, ondelete='cascade')
    sistema_ids = fields.Many2many('safra.system', string='Sistemas que la usan', compute='_compute_sistema_ids')
    case_id = fields.Many2one(
        'safra.formula.case', string='Caso de ejemplo', domain="[('system_id', 'in', sistema_ids)]",
        help='Sus valores van en la instrucción como ejemplo, y con él se prueba la respuesta. Los demás casos de '
             'los sistemas también se prueban.')
    solicitud = fields.Text(string='¿Qué debe hacer la fórmula?',
                            help='En palabras, como se lo explicaría a una persona: qué producto, cuándo y cuánto.')
    prompt = fields.Text(string='Instrucción para la IA', compute='_compute_prompt')
    valores_html = fields.Html(string='Valores que puede usar', compute='_compute_valores_html', sanitize=False)
    respuesta = fields.Text(string='Respuesta de la IA',
                            help='Pegue aquí la respuesta completa; Odoo toma cada parte por su encabezado.')
    resultado_html = fields.Html(string='Así quedaría', compute='_compute_resultado', sanitize=False)
    correccion = fields.Text(string='Pedido de corrección', compute='_compute_resultado')
    hay_problemas = fields.Boolean(compute='_compute_resultado')
    producto_elegido_id = fields.Many2one(
        'product.product', string='Producto a usar',
        help='Si la respuesta no dice qué producto es, o el nombre coincide con varios, elíjalo aquí sin volver a la '
             'IA. Manda sobre el producto de la respuesta.')
    producto_dudoso = fields.Boolean(compute='_compute_resultado')

    @api.depends('formula_id')
    def _compute_sistema_ids(self):
        for wiz in self:
            wiz.sistema_ids = wiz.formula_id._sistemas_que_la_usan() if wiz.formula_id.field_id else False

    # ------------------------------------------------------------------ instrucción
    @api.depends('formula_id', 'case_id', 'solicitud')
    def _compute_prompt(self):
        for wiz in self:
            wiz.prompt = wiz._armar_prompt() if wiz.formula_id else ''

    @api.depends('formula_id', 'case_id')
    def _compute_valores_html(self):
        Ayudante = self.env['safra.formula.ayudante']
        for wiz in self:
            ctx = Ayudante._contexto_caso(wiz.case_id)[0] if wiz.case_id else {}
            wiz.valores_html = Ayudante._html_valores(wiz._sistemas(), ctx)

    def _sistemas(self):
        return self.sistema_ids or self.env['safra.formula.ayudante']._sistemas_ldm()

    @staticmethod
    def _seccion(titulo, lineas):
        return '== %s ==\n%s' % (titulo, '\n'.join(lineas))

    def _armar_prompt(self):
        self.ensure_one()
        Ayudante = self.env['safra.formula.ayudante']
        caso = self.case_id
        ctx, errores_variables = {}, {}
        if caso:
            ctx, errores_variables, _error = Ayudante._contexto_caso(caso)
        catalogo = Ayudante._catalogo(self._sistemas(), ctx)
        partes = [
            'Eres un asistente que escribe fórmulas de lista de materiales (LdM) en Odoo para Safra, una fábrica '
            'de persianas. Con lo que pide el usuario al final, escribe la fórmula siguiendo TODAS las reglas y '
            'responde SOLO con el FORMATO DE RESPUESTA. Usa únicamente las variables, campos, funciones, grupos y '
            'productos de las listas: si algo de lo pedido no se puede o falta un dato, haz lo más razonable y '
            'dilo en PREGUNTAS. No inventes nombres, códigos ni valores.',
            self._seccion_que_es(),
            self._seccion_formula(),
            self._seccion_mismo_campo(),
            self._seccion_reglas(),
            self._seccion_errores(),
            self._seccion_variables(catalogo, caso, errores_variables),
            self._seccion_campos(catalogo),
            self._seccion_funciones(),
            self._seccion_grupos(),
            self._seccion_tablas(),
            self._seccion_productos_pedidos(catalogo),
            self._seccion_productos(),
            self._seccion_ejemplos(),
            self._seccion_formato(),
            self._seccion_leer(),
            self._seccion('LO QUE QUIERO', [(self.solicitud or '').strip()
                                            or '(escriba aquí, en palabras, qué debe hacer la fórmula)']),
        ]
        return '\n\n'.join(p for p in partes if p)

    def _seccion_que_es(self):
        return self._seccion('QUÉ ES UNA FÓRMULA DE LdM', [
            '- Cada persiana que se fabrica pasa por las fórmulas de su sistema. Cada fórmula agrega UN componente '
            '(un producto) a la orden de fabricación, con su consumo para UNA persiana. Odoo lo multiplica por las '
            'unidades.',
            '- Sus partes:',
            '  APLICA SI: condición. Si da False, la fórmula no agrega nada. Vacía = siempre.',
            '  TIPO DE PRODUCTO: cómo se elige el producto:',
            '    Fijo = siempre el mismo producto (su código).',
            "    Grupo por atributo = grupo('Nombre del grupo', valor): el producto del grupo para el valor de la "
            'persiana (casi siempre el color coordinado: color).',
            "    Elegido en el portal = portal('tela'): el producto que eligió el cliente en ese campo.",
            '    Fórmula de producto = una expresión que combina las anteriores (con if / else).',
            '    Validación = no agrega producto: si APLICA SI da True, la persiana queda en revisión con el '
            'mensaje para ingeniería.',
            '  CANTIDAD: consumo por persiana, en la UNIDAD de la fórmula (vacía = la del producto).',
            '  REDONDEO: Ninguno, Hacia arriba (2.1 → 3), Par superior (3 → 4; 14.3 → 16) o N decimales.',
            '  CORTES, ANCHO DE CORTE, ALTO DE CORTE: solo para piezas que se cortan (tela, tubo, perfiles, '
            'varillas): cuántos cortes por persiana y sus medidas en metros. Salen en la orden de corte. Las demás '
            'piezas: ninguno.',
            '- Las medidas van en METROS: ancho 2.5 = 2,50 m; un descuento de 3 cm es 0.03.',
            '- Antes de las fórmulas, Odoo calcula las VARIABLES DEL CATÁLOGO (tubo, desc_tubo…); úsalas por su '
            'nombre en lugar de repetir su cálculo.',
        ])

    def _seccion_formula(self):
        formula = self.formula_id
        campo = formula.field_id
        sistemas = formula._sistemas_que_la_usan()
        alcance = dict(ALCANCE).get(formula.scope, '')
        lineas = [
            'Código: %s · Nombre: %s' % (formula.code, formula.name),
            'Campo general: %s (%s)%s%s%s' % (
                campo.code, campo.name, (' — agrupa: %s' % campo.description) if campo.description else '',
                (' — unidad típica: %s' % campo.uom_text) if campo.uom_text else '',
                ' — va a la orden de corte' if campo.en_orden_corte else ' — no va a la orden de corte'),
            'Alcance: %s. Sistemas en los que entra: %s.' % (
                alcance, ', '.join("%s ('%s')" % (s.name, s.code) for s in sistemas) or 'ninguno todavía'),
            '',
        ]
        nueva = not (formula.condition or formula.product_id or formula.product_expr or formula.validation_message
                     or (formula.qty_expr or '1').strip() != '1')
        if nueva:
            lineas.append('Es una fórmula NUEVA: todavía no tiene nada escrito. Escríbela completa con lo que pide el '
                          'usuario; «también» o «además» en lo que pide se refieren a otras fórmulas o a lo que dice '
                          'en el resto del pedido, no a lo que hay aquí.')
        else:
            lineas.append('Lo que tiene hoy (si el usuario pide cambiar solo una parte, copia las demás tal cual):')
            lineas += ['  ' + l for l in self._formato_actual(formula)]
        return self._seccion('LA FÓRMULA QUE SE ESTÁ ESCRIBIENDO', lineas)

    @api.model
    def _formato_actual(self, formula):
        tipo = dict(TIPO_PRODUCTO).get(formula.product_type, '')
        if formula.product_type == 'fijo':
            producto = formula.product_id.default_code or formula.product_id.display_name or ''
        elif formula.product_type == 'validacion':
            producto = formula.validation_message or ''
        else:
            producto = formula.product_expr or ''
        if formula.product_type == 'validacion':
            return ['APLICA SI: %s' % (formula.condition or 'siempre'), 'TIPO DE PRODUCTO: %s' % tipo,
                    'PRODUCTO: %s' % (producto or '(vacío)'), 'CANTIDAD: no aplica', 'UNIDAD: no aplica',
                    'REDONDEO: Ninguno', 'CORTES: ninguno', 'ANCHO DE CORTE: ninguno', 'ALTO DE CORTE: ninguno']
        redondeo = dict(REDONDEO).get(formula.rounding, '')
        if formula.rounding == 'decimales':
            redondeo = '%s decimales' % formula.rounding_digits
        return [
            'APLICA SI: %s' % (formula.condition or 'siempre'),
            'TIPO DE PRODUCTO: %s' % tipo,
            'PRODUCTO: %s' % (producto or '(vacío)'),
            'CANTIDAD: %s' % (formula.qty_expr or '1'),
            'UNIDAD: %s' % (formula.uom_id.name or 'la del producto'),
            'REDONDEO: %s' % redondeo,
            'CORTES: %s' % (formula.cut_qty_expr or 'ninguno'),
            'ANCHO DE CORTE: %s' % (formula.cut_width_expr or 'ninguno'),
            'ALTO DE CORTE: %s' % (formula.cut_height_expr or 'ninguno'),
        ]

    def _seccion_mismo_campo(self):
        formula = self.formula_id
        otras = self.env['safra.formula'].search([('field_id', '=', formula.field_id.id), ('active', '=', True),
                                                  ('code', '!=', formula.code)])
        if not otras:
            return ''
        lineas = ['(Para no repetir ni contradecir: si dos fórmulas del mismo campo aplican a la vez, la persiana '
                  'lleva los dos productos.)']
        for otra in otras:
            lineas.append('- %s · %s · %s%s — Aplica si: %s — Producto: %s — Cantidad: %s' % (
                otra.code, otra.name, dict(ALCANCE).get(otra.scope, ''),
                (' (%s)' % ', '.join(otra.system_ids.mapped('name'))) if otra.system_ids else '',
                otra.condition or 'siempre', self._producto_texto(otra), otra.qty_expr or '1'))
        return self._seccion('OTRAS FÓRMULAS DEL MISMO CAMPO', lineas)

    @api.model
    def _producto_texto(self, formula):
        if formula.product_type == 'fijo':
            return '%s (fijo: %s)' % (formula.product_id.default_code or '', formula.product_id.name or '')
        if formula.product_type == 'validacion':
            return 'validación: «%s»' % (formula.validation_message or '')
        return formula.product_expr or ''

    def _seccion_reglas(self):
        return self._seccion('REGLAS DEL CÓDIGO', [
            '- Lenguaje: Python restringido. Una sola expresión por parte (o un bloque de varias líneas que termina '
            'en  result = valor). Sin import, def, clases ni archivos.',
            '- Decimales con PUNTO: 0.025. Nunca coma decimal (2,5 se lee como dos números).',
            "- Texto entre comillas rectas simples: 'R16'. Números sin comillas.",
            '- Palabras en inglés: and, or, not, in, if, else. Comparar: ==, !=, >, >=, <, <=.',
            "- Varios valores: tubo in ('R8', 'R16').",
            "- Si / si no: valor_si if condición else valor_si_no. Ej.: 0.04 if motorizado else 0.03",
            "- Tabla de valores: {'R8': 0.025, 'R16': 0.03}[tubo]; si puede llegar otro valor, "
            "{'R8': 0.025}.get(tubo, 0.03).",
            '- Verdadero/falso: la variable sola o con not: motorizado, not motorizado.',
        ])

    def _seccion_errores(self):
        return self._seccion('ERRORES QUE NO DEBES COMETER', [
            '1. Inventar variables, campos, grupos, valores o códigos de producto que no estén en las listas.',
            "2. Escribir un valor distinto al de la lista (mayúsculas, tildes, espacios): 'Cuadrado', no "
            "'cuadrado'; 'Café', no 'Cafe'.",
            "3. Confundir color: aquí color es el COLOR COORDINADO de la persiana ('Blanco', 'Ivory', 'Café', "
            "'Gris', 'Negro'), no el color de la tela. La tela se toma con portal('tela').",
            "4. Confundir perfil: es el TIPO de perfil ('Estándar', 'Cuadrado', 'Lujo', 'Plus', 'Deluxe', "
            "'Deluxe Nuevo'), no el código del producto. El producto del perfil elegido es portal('perfil').",
            "5. Tratar tubo como número: es texto. tubo == 'R8' (no tubo == 8); tubo == '2.5' (con comillas).",
            '6. Poner la condición en CANTIDAD o la cantidad en APLICA SI. CANTIDAD debe dar un número.',
            '7. Usar centímetros o milímetros: todo en metros (3 cm = 0.03).',
            '8. En una Validación, APLICA SI debe dar True cuando HAY un problema (cuando debe salir el mensaje).',
            "9. Usar en grupo() un grupo que no está en GRUPOS DE INSUMO o un valor que el grupo no tiene.",
            '10. Usar variables del pedido completo (lineas, otras_lineas, pedido, tramo, secuencia_lineas): en '
            'la LdM llegan vacías.',
            '11. Comparar una casilla con texto: motorizado == \'Sí\' está mal; se escribe motorizado.',
            '12. Dejar CORTES, ANCHO DE CORTE o ALTO DE CORTE en piezas que no se cortan (tapas, soportes, '
            'tornillos, empaque): escribe ninguno.',
        ])

    def _seccion_variables(self, catalogo, caso, errores_variables):
        tipos = {'num': 'número', 'texto': 'texto', 'bool': 'verdadero/falso', 'otro': ''}
        titulo = 'VARIABLES'
        if caso:
            titulo += ' (con el valor del caso de prueba «%s» de %s: %s × %s m%s)' % (
                caso.name, caso.system_id.name, caso.ancho, caso.alto,
                ('; opciones: %s' % caso.attributes) if caso.attributes else '')
        lineas = ['Propias de la LdM:']
        for c in catalogo:
            if c['origen'] != 'ldm':
                continue
            lineas.append(self._linea_variable(c, tipos))
        del_catalogo = [c for c in catalogo if c['origen'] == 'catalogo']
        if del_catalogo:
            lineas += ['', 'Variables del catálogo (Odoo las calcula antes de las fórmulas; úsalas por su nombre):']
            for c in del_catalogo:
                linea = self._linea_variable(c, tipos)
                if c['code'] in errores_variables:
                    linea += '  [con este caso no se pudo calcular]'
                lineas.append(linea)
                for formula in (c['formula'] or '').split('\n'):
                    lineas.append('      se calcula: %s' % formula)
        return self._seccion(titulo, lineas)

    @staticmethod
    def _linea_variable(c, tipos):
        valor = (' = %s' % texto_valor(c['valor'])) if c['valor'] is not None else ''
        posibles = ''
        if c['valores']:
            posibles = ' — valores: ' + ', '.join("'%s'" % v for v, _e in c['valores'][:MAX_OPCIONES])
        return '%s%s    # %s — %s%s' % (c['code'], valor, c['label'], tipos.get(c['tipo'], ''), posibles)

    def _seccion_campos(self, catalogo):
        campos = [c for c in catalogo if c['origen'] == 'cotizador']
        if not campos:
            return ''
        lineas = ['(Lo que elige el cliente, por su código. Formato: código = valor del caso    # nombre en pantalla '
                  '— tipo — valores exactos que guarda el portal, con su etiqueta entre paréntesis.)']
        for c in campos:
            valor = (' = %s' % texto_valor(c['valor'])) if c['valor'] is not None else ''
            if c['valores']:
                mostrados = c['valores'][:MAX_OPCIONES]
                tipo = 'uno de: ' + ', '.join(("'%s'" % v) if v == e else "'%s' (%s)" % (v, e) for v, e in mostrados)
                if len(c['valores']) > MAX_OPCIONES:
                    tipo += ' … y %d más' % (len(c['valores']) - MAX_OPCIONES)
            else:
                tipo = {'bool': 'casilla (True/False)', 'num': 'número'}.get(c['tipo'], 'texto')
            lineas.append('%s%s    # %s — %s' % (c['code'], valor, c['label'], tipo))
        return self._seccion('CAMPOS DEL COTIZADOR', lineas)

    def _seccion_funciones(self):
        portal = ', '.join("'%s' (%s)" % (c, l) for c, l in self.env['safra.formula.ayudante']._portal_opciones(
            self._sistemas()))
        return self._seccion('FUNCIONES', [
            "grupo('Nombre del grupo', valor): el producto del grupo para ese valor (nombre exacto de GRUPOS DE "
            "INSUMO). Ej.: grupo('Perfil cuadrado', color).",
            "portal('campo'): el producto elegido en el portal. Campos que acepta: %s." % portal,
            "eti('campo'): la etiqueta de lo elegido en un campo del cotizador ('Si', 'Riel Velcrado'); vacía si no "
            "se eligió. eti('campo', 'Etiqueta', …): verdadero si es una de esas (sin tildes ni mayúsculas). Úsela "
            "en «Aplica si» cuando el campo elige una referencia: el valor del campo es un código, no la etiqueta. "
            "Ej.: eti('coverlight_felpa', 'Si').",
            "producto('código'): el producto por su código. Ej.: producto('I100002294').",
            "tabla('Nombre de la tabla', alto=alto, ancho=ancho): el valor del rango de una tabla de TABLAS POR "
            "RANGOS.",
            'ceil(x) entero hacia arriba, floor(x) hacia abajo, round(x, 2), min(a, b), max(a, b), abs(x), '
            'par_superior(x) (par siguiente: 3 → 4).',
        ])

    def _seccion_grupos(self):
        grupos = self.env['safra.formula.ayudante']._grupos()
        if not grupos:
            return self._seccion('GRUPOS DE INSUMO', ['No hay grupos creados.'])
        lineas = ["(nombre exacto — atributo — valores que tiene; para otro valor el grupo no tiene producto)"]
        lineas += ["'%s' — %s — %s" % (n, a, ', '.join(v) or 'sin productos') for n, a, v in grupos]
        return self._seccion('GRUPOS DE INSUMO', lineas)

    def _seccion_tablas(self):
        tablas = self.env['safra.range.table'].sudo().search([])
        if not tablas:
            return self._seccion('TABLAS POR RANGOS', ['No hay tablas creadas: no uses tabla().'])
        lineas = []
        for tabla in tablas:
            altos = sorted(set(tabla.line_ids.mapped('alto_desde')))
            anchos = sorted(set(tabla.line_ids.mapped('ancho_desde')))
            lineas.append("'%s' — por %s" % (tabla.name, ' y '.join(
                p for p, v in (('alto', altos), ('ancho', anchos)) if len(v) > 1 or (v and v[0])) or 'alto'))
        return self._seccion('TABLAS POR RANGOS', lineas)

    def _productos_pedidos(self, catalogo_codigos=()):
        """Productos cuyo nombre tiene una palabra de lo que pide el usuario («velcro»
        → los cuatro velcros), para que la IA use el código y no tenga que adivinar.
        Las palabras que coinciden con muchos productos (perfil, persiana) no sirven."""
        Product = self.env['product.product']
        productos = Product
        palabras = dict.fromkeys(re.findall(r'[a-z0-9]{4,}', normalizar(self.solicitud or '')))
        for palabra in palabras:
            if palabra in catalogo_codigos:
                continue
            for variante in [palabra] + ([palabra[:-1]] if palabra.endswith('s') else []):
                encontrados = Product.search([('name', 'ilike', variante)], limit=MAX_POR_PALABRA + 1)
                if encontrados:
                    if len(encontrados) <= MAX_POR_PALABRA:
                        productos |= encontrados
                    break
        return productos[:MAX_PRODUCTOS]

    def _seccion_productos_pedidos(self, catalogo):
        # Los códigos y valores de las variables (ancho, Estándar, Blanco) no nombran un producto.
        conocidas = {c['code'] for c in catalogo} | {
            normalizar(v) for c in catalogo for v, _e in (c.get('valores') or [])}
        productos = self._productos_pedidos(conocidas)
        if not productos:
            return ''
        lineas = ['(código — nombre) Productos cuyo nombre tiene una palabra de lo que pide el usuario. Si nombra '
                  'uno de estos, usa su código. Si hay varios parecidos (p. ej. por color o Macho/Hembra) y no es '
                  'claro cuál, usa el más probable y pregúntalo en PREGUNTAS; si cambian según el color de la '
                  'persiana, dilo también en PREGUNTAS (se puede crear un grupo de insumo).']
        lineas += ['%s — %s' % (p.default_code or '', p.name) for p in productos]
        return self._seccion('PRODUCTOS QUE COINCIDEN CON LO QUE PIDE', lineas)

    def _seccion_productos(self):
        formula = self.formula_id
        Formula = self.env['safra.formula']
        productos = self.env['product.product']
        Product = self.env['product.product']
        for f in Formula.search([('field_id', '=', formula.field_id.id)]) | Formula.search([]):
            productos |= f.product_id | f.product_rep_id
            codigos = re.findall(r'''producto\(\s*['"]([^'"]+)['"]''', f.product_expr or '')
            if codigos:
                productos |= Product.search([('default_code', 'in', codigos)])
            if len(productos) >= MAX_PRODUCTOS:
                break
        if not productos:
            return ''
        lineas = ['(código — nombre). Si el usuario nombra un producto, búscalo aquí y usa su código. Si no está aquí '
                  'ni en PRODUCTOS QUE COINCIDEN CON LO QUE PIDE, escribe en PRODUCTO solo el nombre tal como lo '
                  'dijo el usuario (Odoo lo busca por nombre) y dilo en PREGUNTAS.']
        lineas += ['%s — %s' % (p.default_code or '', p.name) for p in productos[:MAX_PRODUCTOS]]
        return self._seccion('PRODUCTOS QUE YA USAN LAS FÓRMULAS', lineas)

    def _seccion_ejemplos(self):
        formula = self.formula_id
        Formula = self.env['safra.formula']
        ejemplos = Formula.search([('field_id', '=', formula.field_id.id), ('test_state', '=', 'ok'),
                                   ('code', '!=', formula.code)], limit=4)
        for tipo in ('grupo', 'portal', 'formula', 'fijo', 'validacion'):
            ejemplos |= Formula.search([('product_type', '=', tipo), ('test_state', '=', 'ok'),
                                        ('code', '!=', formula.code)], limit=2)
        if not ejemplos:
            return ''
        lineas = []
        for i, ejemplo in enumerate(ejemplos[:12], 1):
            lineas.append('%d) %s · %s (campo %s)' % (i, ejemplo.code, ejemplo.name, ejemplo.field_id.code))
            lineas += ['   ' + l for l in self._formato_actual(ejemplo)]
        return self._seccion('EJEMPLOS QUE YA FUNCIONAN', lineas)

    def _seccion_formato(self):
        return self._seccion('FORMATO DE RESPUESTA (obligatorio, en este orden, sin texto antes ni después)', [
            'APLICA SI:',
            '<la condición, o siempre>',
            '',
            'TIPO DE PRODUCTO:',
            '<Fijo | Grupo por atributo | Elegido en el portal | Fórmula de producto | Validación>',
            '',
            'PRODUCTO:',
            "<Fijo: solo el código, p. ej. I100000440. Grupo, Portal o Fórmula: la expresión, p. ej. "
            "grupo('Perfil cuadrado', color). Validación: el mensaje para ingeniería.>",
            '',
            'CANTIDAD:',
            '<expresión del consumo por persiana; en una Validación escribe no aplica>',
            '',
            'UNIDAD:',
            '<la del producto, o el nombre de la unidad: m, cm, Unidades>',
            '',
            'REDONDEO:',
            '<Ninguno | Hacia arriba | Par superior | 3 decimales>',
            '',
            'CORTES:',
            '<cuántos cortes por persiana (casi siempre 1), o ninguno>',
            '',
            'ANCHO DE CORTE:',
            '<expresión en metros, o ninguno>',
            '',
            'ALTO DE CORTE:',
            '<expresión en metros, o ninguno>',
            '',
            'PRUEBA:',
            '<con el caso de prueba de VARIABLES: qué da cada parte, calculado paso a paso>',
            '',
            'PREGUNTAS:',
            '<lo que supusiste o lo que el usuario debe revisar o decidir; si no hay, Ninguna>',
            '',
            'Escribe cada encabezado en MAYÚSCULAS y seguido de dos puntos. El código va sin ``` y sin comentarios.',
        ])

    def _seccion_leer(self):
        return self._seccion('CÓMO LEER LO QUE PIDE EL USUARIO', [
            '- Si nombra un código de las listas (desc_tubo, mult_cadena, perfil_2), es esa variable, exacta.',
            '- Si nombra algo como se ve en pantalla («Perfilería», «Extra cadena»), busca su código en CAMPOS DEL '
            'COTIZADOR o en VARIABLES.',
            "- «con motor», «motorizada» → motorizado; «manual», «de cadena» → not motorizado.",
            '- Campos del portal que aquí son variables: Coordinado → color; Con Motor → motorizado; Extra '
            'Cadena → extra_cadena; Mando / Posición del mando → lado_mando; Orientación del Enrollado → enrolle; '
            'Ancho, Alto, Cantidad → ancho, alto, cantidad; Perfil / Perfilería → perfil (el tipo) o '
            "portal('perfil') (el producto).",
            "- «según el color», «del color de la persiana» → grupo('…', color).",
            "- «la tela que eligió el cliente» → portal('tela'); la segunda tela → portal('tela_2').",
            '- Medidas en palabras: «el ancho menos 3 cm» → ancho - 0.03; «2,50» → 2.5; «150 mm» → 0.15.',
            '- «redondeado hacia arriba», «unidades completas» → REDONDEO Hacia arriba.',
            '- «una por cada 65 cm de ancho» → ceil(ancho / 0.65).',
            '- «mínimo 2» → max(2, …); «máximo 6» → min(6, …).',
            '- Si pide que algo «no salga» o «quede en revisión» cuando pase algo, es una Validación.',
            '- Si pide cambiar solo una parte (p. ej. «que ahora descuente 4 cm»), deja las demás como están hoy.',
            '- Si lo que pide aplica a otros sistemas o cambia el alcance, hazlo con lo que puedas y explícalo en '
            'PREGUNTAS: el alcance y los sistemas se cambian en el formulario de la fórmula.',
        ])

    # ------------------------------------------------------------------ respuesta
    @api.model
    def _leer_respuesta(self, texto):
        """{clave: texto} de cada encabezado de la respuesta, sin ``` ni comillas de
        adorno. Solo trae las partes que vinieron."""
        partes, actual = {}, None
        for linea in (texto or '').splitlines():
            m = _ENCABEZADO.match(linea)
            clave = None
            # Dentro de PRUEBA y PREGUNTAS solo cuenta un encabezado en mayúsculas de una
            # parte que todavía no vino: «Cantidad: 2.46» o «APLICA SI: siempre → True»
            # ahí son la explicación de la IA, no la fórmula.
            if m and not (actual in ('prueba', 'preguntas') and m.group(1) != m.group(1).upper()):
                cabeza = m.group(1).upper()
                clave = next(c for p, c in ENCABEZADOS if re.fullmatch(p, cabeza))
                if actual in ('prueba', 'preguntas') and clave in partes:
                    clave = None
            if clave:
                actual = clave
                partes[actual] = [m.group(2)] if m.group(2).strip() else []
            elif actual:
                partes[actual].append(linea)
        res = {}
        for clave, lineas in partes.items():
            lineas = [l for l in lineas if not l.strip().startswith('```')]
            valor = textwrap.dedent('\n'.join(lineas)).strip().strip('`').strip()
            if clave in ('producto', 'unidad', 'redondeo', 'tipo') and len(valor) > 1 \
                    and valor[0] + valor[-1] in ('«»', '“”', '""'):
                valor = valor[1:-1].strip()
            res[clave] = valor
        return res

    def _interpretar(self, datos):
        """(vals para la fórmula, problemas, avisos) a partir de las partes leídas."""
        formula = self.formula_id
        vals, problemas, avisos = {}, [], []

        def vacio(valor):
            return normalizar(valor).strip('.') in VACIOS

        def sin_cambio(clave):
            return clave not in datos or normalizar(datos[clave]).strip('.') in SIN_CAMBIO

        if not sin_cambio('aplica'):
            vals['condition'] = False if vacio(datos['aplica']) else datos['aplica']
        tipo = formula.product_type
        if not sin_cambio('tipo'):
            clave = normalizar(datos['tipo'])
            tipo = next((t for prefijo, t in TIPOS_RESPUESTA if clave.startswith(prefijo)), None)
            if not tipo:
                tipo = formula.product_type
                avisos.append(_('No reconocí el tipo de producto «%s»: queda %s.') % (
                    datos['tipo'], dict(TIPO_PRODUCTO)[tipo]))
        producto = None if sin_cambio('producto') else datos['producto']
        if producto is not None and 'tipo' not in datos:
            if re.match(r'^grupo\(', producto):
                tipo = 'grupo'
            elif re.match(r'^portal\(', producto):
                tipo = 'portal'
            elif CODIGO_PRODUCTO.fullmatch(producto.strip()):
                tipo = 'fijo'
        vals['product_type'] = tipo
        if tipo == 'fijo' and self.producto_elegido_id:
            vals['product_id'] = self.producto_elegido_id.id
        elif tipo == 'fijo':
            if producto is not None or formula.product_type != 'fijo':
                encontrado, problema = self._buscar_producto(producto or '')
                if problema:
                    problemas.append(problema)
                vals['product_id'] = encontrado.id or False
        elif tipo == 'validacion':
            if producto is not None:
                vals['validation_message'] = ' '.join(producto.split()) or False
        elif producto is not None:
            m = re.match(r'''^producto\(\s*['"]([^'"]+)['"]\s*\)$''', producto.strip())
            if m and tipo == 'formula':
                vals.update(product_type='fijo')
                encontrado, problema = (self.producto_elegido_id, False) if self.producto_elegido_id else \
                    self._buscar_producto(m.group(1))
                if problema:
                    problemas.append(problema)
                vals['product_id'] = encontrado.id or False
            else:
                vals['product_expr'] = producto or False
        if tipo != 'validacion':
            if not sin_cambio('cantidad'):
                vals['qty_expr'] = '1' if vacio(datos['cantidad']) else datos['cantidad']
            if not sin_cambio('unidad'):
                uom, aviso = self._buscar_unidad(datos['unidad'])
                vals['uom_id'] = uom.id or False
                if aviso:
                    avisos.append(aviso)
            if not sin_cambio('redondeo'):
                vals.update(self._leer_redondeo(datos['redondeo'], avisos))
            for clave, campo in (('cortes', 'cut_qty_expr'), ('ancho_corte', 'cut_width_expr'),
                                 ('alto_corte', 'cut_height_expr')):
                if not sin_cambio(clave):
                    vals[campo] = False if vacio(datos[clave]) else datos[clave]
        return vals, problemas, avisos

    def _buscar_producto(self, texto):
        Product = self.env['product.product']
        texto = (texto or '').strip().strip('\'"«»')
        if not texto:
            return Product, _('PRODUCTO: la respuesta no trae el código del producto fijo.')
        m = CODIGO_PRODUCTO.search(texto)
        if m:
            producto = Product.search([('default_code', '=', m.group(1))], limit=1)
            if producto:
                return producto, False
            return Product, _('PRODUCTO: no existe el producto con código %s.') % m.group(1)
        encontrados = Product.search([('name', 'ilike', texto)], limit=9)
        if not encontrados and len(texto.split()) > 1:
            encontrados = Product.search([('name', 'ilike', palabra) for palabra in texto.split()], limit=9)
        if len(encontrados) == 1:
            return encontrados, False
        if encontrados:
            return Product, _('PRODUCTO: «%(t)s» coincide con varios productos (%(p)s%(mas)s): escriba el código '
                              'del que es.') % {
                't': texto, 'p': ', '.join(encontrados[:8].mapped('display_name')),
                'mas': '…' if len(encontrados) > 8 else ''}
        return Product, _('PRODUCTO: no encontré un producto llamado «%s»: escriba el código.') % texto

    def _buscar_unidad(self, texto):
        Uom = self.env['uom.uom']
        clave = normalizar(texto).strip('.')
        if clave in VACIOS:
            return Uom, False
        if clave in UNIDADES:
            uom = self.env.ref(UNIDADES[clave], raise_if_not_found=False)
            if uom:
                return uom, False
        uom = Uom.search([('name', '=ilike', texto.strip())], limit=1)
        if uom:
            return uom, False
        return Uom, _('No reconocí la unidad «%s»: queda la del producto.') % texto

    @api.model
    def _leer_redondeo(self, texto, avisos):
        clave = normalizar(texto)
        if 'decimal' in clave:
            digitos = re.search(r'\d+', clave)
            return {'rounding': 'decimales', 'rounding_digits': int(digitos.group()) if digitos else 3}
        if 'par' in clave:
            return {'rounding': 'par'}
        if 'arriba' in clave or 'ceil' in clave:
            return {'rounding': 'arriba'}
        if clave.strip('.') in VACIOS or 'ningun' in clave or 'sin' in clave:
            return {'rounding': 'ninguno'}
        avisos.append(_('No reconocí el redondeo «%s»: queda como estaba.') % texto)
        return {}

    @api.depends('respuesta', 'case_id', 'formula_id', 'producto_elegido_id')
    def _compute_resultado(self):
        Ayudante = self.env['safra.formula.ayudante']
        for wiz in self:
            wiz.correccion = False
            wiz.hay_problemas = False
            wiz.producto_dudoso = False
            if not (wiz.respuesta or '').strip() or not wiz.formula_id:
                wiz.resultado_html = False
                continue
            datos = wiz._leer_respuesta(wiz.respuesta)
            if not datos:
                wiz.resultado_html = Markup('<div class="alert alert-warning mb-0">%s</div>') % _(
                    'No encontré los encabezados (APLICA SI:, PRODUCTO:, CANTIDAD:…). Pegue la respuesta completa '
                    'de la IA, o pídale que respete el FORMATO DE RESPUESTA.')
                wiz.hay_problemas = True
                continue
            vals, problemas, avisos = wiz._interpretar(datos)
            memoria = Ayudante._formula_en_memoria(wiz.formula_id, vals)
            caso = wiz.case_id._origin or Ayudante._caso_por_defecto(memoria)
            sin_leer = False
            for campo, rotulo in (('condition', 'APLICA SI'), ('product_expr', 'PRODUCTO'),
                                  ('qty_expr', 'CANTIDAD'), ('cut_qty_expr', 'CORTES'),
                                  ('cut_width_expr', 'ANCHO DE CORTE'), ('cut_height_expr', 'ALTO DE CORTE')):
                error = error_sintaxis(vals.get(campo)) if vals.get(campo) else False
                if error:
                    sin_leer = True
                    problemas.append('%s: %s' % (rotulo, error.split('\n')[0]))
            # Si el producto no se encontró, el aviso de arriba ya lo dice (con los candidatos):
            # la prueba con cada caso no lo repite.
            sin_producto = any(p.startswith('PRODUCTO:') for p in problemas) or (
                memoria.product_type == 'fijo' and not memoria.product_id)
            wiz.producto_dudoso = sin_producto or bool(wiz.producto_elegido_id)
            try:
                revision = Ayudante._revisar(memoria, caso, todos=True, con_errores=not (sin_leer or sin_producto))
            except Exception as e:  # noqa: BLE001 — se muestra para corregir
                revision = {'html': Markup(''), 'errores': [str(e)], 'avisos': []}
            if sin_producto:
                falta = _('Producto: elija el producto.')
                revision['errores'] = [e for e in revision['errores'] if not e.endswith(falta)]
                if not any(p.startswith('PRODUCTO:') for p in problemas):
                    problemas.append(_('PRODUCTO: la respuesta no dice qué producto es: elíjalo en «Producto a '
                                       'usar» o pida a la IA el código.'))
            # Si algo no se puede leer, la prueba con los casos repite ese mismo error.
            if sin_leer:
                revision['errores'] = []
            todos = problemas + [e for e in revision['errores'] if e not in problemas]
            wiz.hay_problemas = bool(todos or revision['avisos'])
            partes = [wiz._html_partes(memoria, datos)]
            if datos.get('preguntas') and normalizar(datos['preguntas']).strip('.') not in ('ninguna', 'ninguno'):
                lineas = [linea.strip().lstrip('-•*·').strip() for linea in datos['preguntas'].splitlines()]
                partes.append(Markup('<div class="alert alert-info py-1 px-2 mb-1 small"><b>%s</b><ul class="mb-0">'
                                     '%s</ul></div>') % (_('La IA pregunta o avisa:'), Markup('').join(
                                         Markup('<li>%s</li>') % linea for linea in lineas if linea)))
            if problemas or avisos:
                partes.append(Markup('<div class="alert alert-%s py-1 px-2 mb-1 small"><ul class="mb-0">%s</ul></div>')
                              % ('danger' if problemas else 'warning',
                                 Markup('').join(Markup('<li>%s</li>') % p for p in problemas + avisos)))
            partes.append(revision['html'])
            otros = [e for e in revision['errores'] if not e.startswith('%s:' % caso.name)] if caso else []
            if otros:
                partes.append(Markup('<div class="alert alert-danger py-1 px-2 mt-1 mb-0 small"><b>%s</b><ul '
                                     'class="mb-0">%s</ul></div>') % (_('Con los otros casos:'), Markup('').join(
                                         Markup('<li>%s</li>') % e for e in otros)))
            wiz.resultado_html = Markup('').join(partes)
            if wiz.hay_problemas:
                wiz.correccion = wiz._texto_correccion(todos, revision['avisos'], caso)

    def _html_partes(self, memoria, datos):
        filas = [(_('Aplica si'), memoria.condition or _('siempre')),
                 (_('Tipo de producto'), dict(TIPO_PRODUCTO).get(memoria.product_type, ''))]
        if memoria.product_type == 'fijo':
            filas.append((_('Producto'), memoria.product_id.display_name or _('(no encontrado)')))
        elif memoria.product_type == 'validacion':
            filas.append((_('Mensaje'), memoria.validation_message or ''))
        else:
            filas.append((_('Fórmula de producto'), memoria.product_expr or ''))
        if memoria.product_type != 'validacion':
            redondeo = dict(REDONDEO).get(memoria.rounding, '')
            if memoria.rounding == 'decimales':
                redondeo = _('%s decimales') % memoria.rounding_digits
            filas += [(_('Cantidad'), memoria.qty_expr or '1'), (_('Unidad'), memoria.uom_id.name or _('la del producto')),
                      (_('Redondeo'), redondeo)]
            if memoria.cut_qty_expr or memoria.cut_width_expr or memoria.cut_height_expr:
                filas.append((_('Corte'), '%s × %s × %s' % (memoria.cut_qty_expr or '0', memoria.cut_width_expr or '—',
                                                           memoria.cut_height_expr or '—')))
        return Markup('<table class="table table-sm table-bordered mb-1 small" style="table-layout: auto;"><tbody>%s</tbody>'
                      '</table>') % Markup(
            '').join(Markup('<tr><td class="fw-bold pe-3" style="width: 170px;">%s</td><td><code>%s</code></td></tr>')
                     % f for f in filas)

    def _texto_correccion(self, errores, avisos, caso):
        lineas = ['Probé tu fórmula en Odoo%s y tiene estos problemas:' % (
            (' con el caso «%s» y los demás casos del sistema' % caso.name) if caso else '')]
        lineas += ['- %s' % e for e in errores]
        lineas += ['- Revisar: %s' % a for a in avisos]
        lineas += ['', 'Corrígela con las listas de la instrucción (variables, valores exactos, grupos y productos) '
                       'y responde otra vez con el FORMATO DE RESPUESTA completo, todos los encabezados.']
        return '\n'.join(lineas)

    # ------------------------------------------------------------------ acciones
    def _guardar_solicitud(self):
        for wiz in self:
            if (wiz.solicitud or False) != (wiz.formula_id.solicitud_ia or False):
                wiz.formula_id.solicitud_ia = wiz.solicitud or False

    def action_cerrar(self):
        self._guardar_solicitud()
        return {'type': 'ir.actions.act_window_close'}

    def action_aplicar(self):
        self.ensure_one()
        datos = self._leer_respuesta(self.respuesta)
        if not datos:
            raise UserError(_('No encontré los encabezados de la respuesta (APLICA SI:, PRODUCTO:, CANTIDAD:…). '
                              'Pegue la respuesta completa de la IA.'))
        vals, problemas, _avisos = self._interpretar(datos)
        memoria = self.env['safra.formula.ayudante']._formula_en_memoria(self.formula_id, vals)
        if memoria.product_type == 'fijo' and not memoria.product_id \
                and not any(p.startswith('PRODUCTO:') for p in problemas):
            problemas.append(_('PRODUCTO: la respuesta no dice qué producto es: elíjalo en «Producto a usar» o pida '
                               'a la IA el código.'))
        if problemas:
            raise UserError(_('Antes de pasarla hay que corregir:\n\n%s\n\nCopie el «Pedido de corrección» en la IA, '
                              'o corrija la respuesta aquí mismo.') % '\n'.join(problemas))
        self._guardar_solicitud()
        try:
            self.formula_id.write(vals)
        except ValidationError as e:
            raise UserError(_('La fórmula que devolvió la IA tiene un problema:\n\n%s\n\nCopie este mensaje en la IA y '
                              'pídale que la corrija.') % e.args[0]) from e
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'type': 'success' if self.formula_id.test_state != 'error' else 'warning',
                'title': _('Fórmula actualizada'),
                'message': _('Revise la vista previa con varios casos: la IA se puede equivocar.')
                if self.formula_id.test_state != 'error' else self.formula_id.test_message,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
