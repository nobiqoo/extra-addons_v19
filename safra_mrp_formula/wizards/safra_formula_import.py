# -*- coding: utf-8 -*-
import base64
import datetime
import io
import logging
import re

import openpyxl
from markupsafe import Markup
from openpyxl.styles import Font, PatternFill

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.safra_mrp_cotizador.models.mrp_routing import ETAPAS

from ..models.comun import normalizar
from ..models.safra_formula import ALCANCE, REDONDEO, TIPO_PRODUCTO
from ..models.safra_formula_variable import ALCANCE_VARIABLE
from .plantilla_ayuda import agregar_ayudas

_logger = logging.getLogger(__name__)

HOJAS = [
    ('Campos', ['Código', 'Nombre', 'Qué agrupa', 'Unidad típica', 'Secuencia', 'Etapa', 'Tipo de pieza',
                'Orden de corte', 'Ubicación de origen', 'Activo']),
    ('Grupos', ['Grupo', 'Atributo', 'Valor', 'Código de producto']),
    ('Tablas', ['Tabla', 'Alto desde', 'Alto hasta', 'Ancho desde', 'Ancho hasta', 'Valor']),
    ('Sistemas', ['Código sistema', 'Nombre', 'Producto fabricado', 'Ficha de origen', 'Ubicación accesorios',
                  'Ubicación motorizada']),
    ('Valores de prueba', ['Sistema', 'Caso', 'Ancho', 'Alto', 'Cantidad', 'Tela', 'Tela 2', 'Atributos',
                           'Producto esperado', 'Cantidad esperada', 'Ancho corte esperado', 'Alto corte esperado']),
    ('Variables', ['Código', 'Nombre', 'Alcance', 'Sistemas', 'Secuencia', 'Fórmula', 'Activa']),
    ('Fórmulas', ['Código', 'Campo', 'Nombre', 'Alcance', 'Sistemas', 'Secuencia', 'Aplica si', 'Tipo de producto',
                  'Producto o fórmula de producto', 'Producto representativo', 'Fórmula de cantidad', 'Unidad',
                  'Redondeo', 'Cortes', 'Ancho de corte', 'Alto de corte', 'Ancho estampado', 'Alto estampado',
                  'Nota de planta', 'Ubicación de origen', 'Vigente desde', 'Vigente hasta', 'Ficha de origen',
                  'Activa']),
]
SI = {'si', 'x', '1', 'true', 'verdadero', 'yes'}
NO = {'no', '0', 'false', 'falso'}
UNIDADES = {'und': 'uom.product_uom_unit', 'unidad': 'uom.product_uom_unit', 'unidades': 'uom.product_uom_unit',
            'u': 'uom.product_uom_unit', 'un': 'uom.product_uom_unit', 'm': 'uom.product_uom_meter',
            'mt': 'uom.product_uom_meter', 'mts': 'uom.product_uom_meter', 'metro': 'uom.product_uom_meter',
            'metros': 'uom.product_uom_meter'}


class _Simulacion(Exception):
    """Deshace todo lo cargado al terminar la simulación."""


class SafraFormulaImport(models.TransientModel):
    """Importar fórmulas: la plantilla de Excel (una hoja por tipo de dato) se simula
    primero —sintaxis, productos y nombres que existan, prueba con los valores de
    prueba— y solo se guarda al confirmar. Cada fila lleva su código: si ya existe, la
    actualiza; si no, la crea."""
    _name = 'safra.formula.import'
    _description = 'Importar / exportar fórmulas de LdM Safra'

    archivo = fields.Binary(string='Plantilla (.xlsx)')
    nombre_archivo = fields.Char(string='Nombre del archivo')
    estado = fields.Selection([('inicio', 'Sin simular'), ('simulado', 'Simulado'), ('cargado', 'Cargado')],
                              default='inicio', readonly=True)
    reporte = fields.Html(string='Reporte', readonly=True, sanitize=False)

    @api.onchange('archivo')
    def _onchange_archivo(self):
        self.estado = 'inicio'
        self.reporte = False

    # ------------------------------------------------------------------ acciones
    def _reabrir(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form',
                'target': 'new', 'name': _('Importar fórmulas')}

    def action_simular(self):
        self.ensure_one()
        reporte = self._procesar(guardar=False)
        self.write({'estado': 'simulado', 'reporte': self._html_reporte(reporte, guardado=False)})
        return self._reabrir()

    def action_confirmar(self):
        self.ensure_one()
        if self.estado != 'simulado':
            raise UserError(_('Simule primero la carga.'))
        reporte = self._procesar(guardar=True)
        self.write({'estado': 'cargado', 'reporte': self._html_reporte(reporte, guardado=True)})
        return self._reabrir()

    def action_exportar(self):
        contenido = self._exportar()
        adjunto = self.env['ir.attachment'].create({
            'name': 'Catalogo_formulas_LdM_Safra_%s.xlsx' % fields.Date.context_today(self).strftime('%Y%m%d'),
            'datas': base64.b64encode(contenido),
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            'res_model': self._name, 'res_id': self.id or 0,
        })
        return {'type': 'ir.actions.act_url', 'url': '/web/content/%s?download=true' % adjunto.id, 'target': 'self'}

    # ------------------------------------------------------------------ lectura
    def _libro(self):
        if not self.archivo:
            raise UserError(_('Adjunte la plantilla de Excel.'))
        try:
            return openpyxl.load_workbook(io.BytesIO(base64.b64decode(self.archivo)), data_only=True)
        except Exception as e:  # noqa: BLE001 — archivo que no es Excel
            raise UserError(_('No se pudo leer el archivo: %s') % e) from e

    @staticmethod
    def _filas(libro, hoja):
        """[(número de fila, {encabezado normalizado: valor})] de la hoja; [] si no está."""
        ws = next((w for w in libro.worksheets if normalizar(w.title) == normalizar(hoja)), None)
        if ws is None:
            return None
        filas = list(ws.iter_rows(values_only=True))
        if not filas:
            return []
        encabezados = [normalizar(c) for c in filas[0]]
        res = []
        for num, fila in enumerate(filas[1:], start=2):
            if all(v in (None, '') for v in fila):
                continue
            res.append((num, {encabezados[i]: v for i, v in enumerate(fila) if i < len(encabezados) and encabezados[i]}))
        return res

    @staticmethod
    def _txt(valor):
        if valor is None:
            return ''
        if isinstance(valor, float) and valor.is_integer():
            return str(int(valor))
        return str(valor).strip()

    @staticmethod
    def _num(valor, defecto=None):
        if valor in (None, ''):
            return defecto
        if isinstance(valor, (int, float)):
            return float(valor)
        try:
            return float(str(valor).strip().replace(',', '.'))
        except ValueError:
            raise UserError(_('«%s» no es un número.') % valor) from None

    @staticmethod
    def _bool(valor, defecto=True):
        texto = normalizar(valor)
        if texto in SI:
            return True
        if texto in NO:
            return False
        return defecto

    @staticmethod
    def _fecha(valor):
        if valor in (None, ''):
            return False
        if isinstance(valor, datetime.datetime):
            return valor.date()
        if isinstance(valor, datetime.date):
            return valor
        texto = str(valor).strip()
        for formato in ('%Y-%m-%d', '%d/%m/%Y', '%d-%m-%Y'):
            try:
                return datetime.datetime.strptime(texto, formato).date()
            except ValueError:
                continue
        raise UserError(_('«%s» no es una fecha (use AAAA-MM-DD).') % valor)

    @staticmethod
    def _opcion(valor, opciones, que, defecto=None):
        texto = normalizar(valor)
        if not texto:
            if defecto is None:
                raise UserError(_('Falta %s.') % que)
            return defecto
        for clave, rotulo in opciones:
            if texto in (normalizar(clave), normalizar(rotulo)):
                return clave
        raise UserError(_('%(que)s «%(v)s» no es válido. Use: %(o)s.') % {
            'que': que, 'v': valor, 'o': ', '.join(r for _k, r in opciones)})

    def _alcance(self, valor):
        texto = normalizar(valor)
        if 'reempl' in texto:
            return 'reemplaza'
        if 'adic' in texto:
            return 'adiciona'
        if 'excep' in texto:
            return 'excepcion'
        if not texto or 'global' in texto:
            return 'global'
        return self._opcion(valor, ALCANCE, _('El alcance'))

    def _tipo_producto(self, valor):
        texto = normalizar(valor)
        if texto.startswith('fij'):
            return 'fijo'
        if texto.startswith('grup'):
            return 'grupo'
        if 'portal' in texto or 'elegid' in texto:
            return 'portal'
        if texto.startswith('formul'):
            return 'formula'
        if texto.startswith('valid'):
            return 'validacion'
        return self._opcion(valor, TIPO_PRODUCTO, _('El tipo de producto'))

    def _redondeo(self, valor):
        texto = normalizar(valor)
        decimales = re.match(r'^(\d+)\s*decimal', texto)
        if decimales:
            return 'decimales', int(decimales.group(1))
        if not texto or texto.startswith('ningun'):
            return 'ninguno', 3
        if 'arriba' in texto:
            return 'arriba', 3
        if 'par' in texto:
            return 'par', 3
        return self._opcion(valor, REDONDEO, _('El redondeo')), 3

    def _producto(self, codigo, que=None):
        codigo = self._txt(codigo)
        if not codigo:
            return self.env['product.product']
        prod = self.env['product.product'].search([('default_code', '=', codigo)], limit=1)
        if not prod:
            raise UserError(_('%(que)s: no existe el producto %(c)s.') % {'que': que or _('Producto'), 'c': codigo})
        return prod

    def _unidad(self, valor):
        texto = normalizar(valor)
        if not texto:
            return self.env['uom.uom']
        uom = self.env['uom.uom'].search([]).filtered(lambda u: normalizar(u.name) == texto)[:1]
        if not uom and texto in UNIDADES:
            uom = self.env.ref(UNIDADES[texto], raise_if_not_found=False)
        if not uom:
            raise UserError(_('No existe la unidad «%s».') % valor)
        return uom

    def _sistema(self, valor):
        texto = self._txt(valor)
        System = self.env['safra.system'].with_context(active_test=False)
        sistema = System.search([('code', '=', texto)], limit=1)
        if not sistema and texto:
            sistema = System.search([('active', '=', True)]).filtered(
                lambda s: normalizar(s.name) == normalizar(texto)
                or (s.code or '').lstrip('0') == texto.lstrip('0'))[:1]
        if not sistema:
            raise UserError(_('No existe el sistema «%s».') % texto)
        return sistema

    def _sistemas(self, valor):
        partes = [p.strip() for p in re.split(r'[,;\n]+', self._txt(valor)) if p.strip()]
        sistemas = self.env['safra.system']
        for parte in partes:
            sistemas |= self._sistema(parte)
        return sistemas

    def _campo(self, valor):
        codigo = self._txt(valor).upper()
        campo = self.env['safra.formula.field'].with_context(active_test=False).search([('code', '=', codigo)],
                                                                                         limit=1)
        if not campo:
            raise UserError(_('No existe el campo general «%s».') % codigo)
        return campo

    def _ubicacion(self, valor):
        """Ubicación interna por su código de bodega SAP / KISS (10013-8), su nombre completo
        (WH/PERFILERIA) o su nombre corto (PERFILERIA). Acepta «10013-8 PERFILERIA»."""
        texto = self._txt(valor)
        Loc = self.env['stock.location']
        if not texto:
            return Loc
        internas = Loc.search([('usage', '=', 'internal'), ('company_id', 'in', (False, self.env.company.id))])
        clave, primera = normalizar(texto), texto.split()[0]
        loc = Loc
        if 'safra_codigo_sap' in Loc._fields:
            loc = internas.filtered(lambda l: l.safra_codigo_sap and l.safra_codigo_sap.strip() in (texto, primera))
        if not loc:
            loc = internas.filtered(lambda l: normalizar(l.complete_name) == clave)
        if not loc:
            loc = internas.filtered(lambda l: normalizar(l.name) == clave)
        if not loc:
            raise UserError(_('No existe la ubicación interna «%s» (Inventario › Configuración › Ubicaciones).') % texto)
        if len(loc) > 1:
            raise UserError(_('«%(t)s» coincide con varias ubicaciones (%(u)s): escriba el nombre completo.') % {
                't': texto, 'u': ', '.join(loc.mapped('complete_name'))})
        return loc

    def _poner_ubicacion(self, fila, columna, campo, vals, avisos):
        """Si la hoja trae la columna, pone la ubicación en vals. Una ubicación que no existe
        no rechaza la fila (el resto sí se carga): queda como aviso y no se cambia."""
        if columna not in fila:
            return
        try:
            vals[campo] = self._ubicacion(fila.get(columna)).id or False
        except UserError as e:
            avisos.append(_('%s La ubicación no se cambia.') % e.args[0])

    @staticmethod
    def _nombre_ubicacion(loc):
        if not loc:
            return ''
        return ('safra_codigo_sap' in loc._fields and loc.safra_codigo_sap) or loc.complete_name

    def _tela(self, codigo):
        codigo = self._txt(codigo)
        if not codigo:
            return self.env['safra.fabric.color']
        tela = self.env['safra.fabric.color'].search([('product_tmpl_id.default_code', '=', codigo)], limit=1)
        if not tela:
            raise UserError(_('La tela %s no está en Referencias / Telas del cotizador.') % codigo)
        return tela

    # ------------------------------------------------------------------ carga
    def _procesar(self, guardar):
        libro = self._libro()
        reporte = {'ok': {}, 'rechazadas': [], 'avisos': [], 'faltan': []}
        try:
            with self.env.cr.savepoint():
                self._cargar(libro, reporte)
                if not guardar:
                    raise _Simulacion()
        except _Simulacion:
            pass
        return reporte

    def _fila(self, reporte, hoja, num, funcion):
        try:
            with self.env.cr.savepoint():
                aviso = funcion()
            reporte['ok'][hoja] = reporte['ok'].get(hoja, 0) + 1
            if aviso:
                reporte['avisos'].append((hoja, num, aviso))
        except Exception as e:  # noqa: BLE001 — cada fila se rechaza con su motivo
            mensaje = e.args[0] if isinstance(e, UserError) and e.args else str(e)
            reporte['rechazadas'].append((hoja, num, mensaje))

    def _cargar(self, libro, reporte):
        cargar = {
            'Campos': self._cargar_campo, 'Grupos': self._cargar_grupo, 'Tablas': self._cargar_tabla,
            'Sistemas': self._cargar_sistema, 'Valores de prueba': self._cargar_caso,
            'Variables': self._cargar_variable, 'Fórmulas': self._cargar_formula,
        }
        tocados = {'grupos': set(), 'tablas': set(), 'casos': set(), 'sistemas': set()}
        for hoja, _columnas in HOJAS:
            filas = self._filas(libro, hoja)
            if filas is None:
                reporte['faltan'].append(hoja)
                continue
            for num, fila in filas:
                self._fila(reporte, hoja, num, lambda fila=fila: cargar[hoja](fila, tocados))
        # Avisos de grupos incompletos y de fórmulas que se solapan.
        for grupo in self.env['safra.component.group'].browse(tocados['grupos']).exists():
            faltan = grupo._colores_faltantes()
            if faltan:
                reporte['avisos'].append(('Grupos', '', _('%(g)s: faltan colores coordinados %(c)s.') % {
                    'g': grupo.name, 'c': ', '.join(faltan)}))
        self._avisar_solapes(reporte)

    def _avisar_solapes(self, reporte):
        """Dos fórmulas del mismo campo que dan el mismo producto en el mismo caso."""
        Engine = self.env['safra.formula.engine']
        for sistema in self.env['safra.system'].search([('formula_case_ids', '!=', False)]):
            for caso in sistema.formula_case_ids:
                res = Engine._calcular(caso._linea_virtual(), sistema)
                vistos = {}
                for comp in res['componentes']:
                    # «Adiciona» suma a propósito (p. ej. la segunda tela del 2 en 1).
                    if comp.get('kit') or comp['formula'].scope == 'adiciona':
                        continue
                    clave = (comp['campo'].id, comp['producto'].id)
                    if clave in vistos and vistos[clave] != comp['formula']:
                        reporte['avisos'].append(('Fórmulas', '', _(
                            '%(s)s, caso %(c)s: %(a)s y %(b)s aplican a la vez con %(p)s.') % {
                            's': sistema.name, 'c': caso.name, 'a': vistos[clave].code, 'b': comp['formula'].code,
                            'p': comp['producto'].display_name}))
                    vistos[clave] = comp['formula']

    def _cargar_campo(self, fila, tocados):
        codigo = self._txt(fila.get('codigo')).upper()
        if not codigo:
            raise UserError(_('Falta el código.'))
        Campo = self.env['safra.formula.field'].with_context(active_test=False)
        tipos = self.env['stock.move']._fields['safra_tipo_pieza'].selection
        vals = {
            'code': codigo,
            'name': self._txt(fila.get('nombre')) or codigo,
            'description': self._txt(fila.get('que agrupa')),
            'uom_text': self._txt(fila.get('unidad tipica')),
            'sequence': int(self._num(fila.get('secuencia'), 10)),
            'safra_etapa': self._opcion(fila.get('etapa'), ETAPAS, _('La etapa'), False) or False,
            'tipo_pieza': self._opcion(fila.get('tipo de pieza'), tipos, _('El tipo de pieza'), 'kit'),
            'en_orden_corte': self._bool(fila.get('orden de corte'), False),
            'active': self._bool(fila.get('activo'), True),
        }
        avisos = []
        self._poner_ubicacion(fila, 'ubicacion de origen', 'location_id', vals, avisos)
        campo = Campo.search([('code', '=', codigo)], limit=1)
        campo.write(vals) if campo else Campo.create(vals)
        return ' '.join(avisos)

    def _cargar_grupo(self, fila, tocados):
        nombre = self._txt(fila.get('grupo'))
        valor = self._txt(fila.get('valor'))
        if not nombre or not valor:
            raise UserError(_('Faltan el grupo o el valor.'))
        producto = self._producto(fila.get('codigo de producto'), _('Código de producto'))
        if not producto:
            raise UserError(_('Falta el código de producto.'))
        Grupo = self.env['safra.component.group'].with_context(active_test=False)
        grupo = Grupo._buscar(nombre) or Grupo.create({'name': nombre})
        if self._txt(fila.get('atributo')):
            grupo.attribute = self._txt(fila.get('atributo'))
        linea = grupo.line_ids.filtered(lambda l: normalizar(l.value) == normalizar(valor))[:1]
        if linea:
            linea.product_id = producto
        else:
            grupo.write({'line_ids': [fields.Command.create({'value': valor, 'product_id': producto.id})]})
        tocados['grupos'].add(grupo.id)

    def _cargar_tabla(self, fila, tocados):
        nombre = self._txt(fila.get('tabla'))
        valor = self._num(fila.get('valor'))
        if not nombre or valor is None:
            raise UserError(_('Faltan la tabla o el valor.'))
        Tabla = self.env['safra.range.table'].with_context(active_test=False)
        tabla = Tabla.search([]).filtered(lambda t: normalizar(t.name) == normalizar(nombre))[:1] \
            or Tabla.create({'name': nombre})
        if tabla.id not in tocados['tablas']:
            # La hoja trae la tabla completa: sus rangos se reemplazan.
            tabla.line_ids.unlink()
            tocados['tablas'].add(tabla.id)
        tabla.write({'line_ids': [fields.Command.create({
            'sequence': len(tabla.line_ids) + 1,
            'alto_desde': self._num(fila.get('alto desde'), 0.0), 'alto_hasta': self._num(fila.get('alto hasta'), 0.0),
            'ancho_desde': self._num(fila.get('ancho desde'), 0.0),
            'ancho_hasta': self._num(fila.get('ancho hasta'), 0.0), 'value': valor})]})

    def _cargar_sistema(self, fila, tocados):
        sistema = self._sistema(fila.get('codigo sistema'))
        aviso = False
        producto = self._txt(fila.get('producto fabricado'))
        if producto and producto != (sistema.product_tmpl_id.default_code or ''):
            aviso = _('%(s)s: el producto fabricado del cotizador es %(a)s, no %(b)s (no se cambia aquí).') % {
                's': sistema.name, 'a': sistema.product_tmpl_id.default_code or _('(ninguno)'), 'b': producto}
        campos = self.env['safra.formula.field'].with_context(active_test=False).search([])
        usa = sistema.formula_field_ids
        for campo in campos:
            clave = normalizar(campo.code)
            if clave in fila:
                usa = (usa | campo) if self._bool(fila[clave], False) else (usa - campo)
        vals = {'formula_field_ids': [fields.Command.set(usa.ids)]}
        if self._txt(fila.get('ficha de origen')):
            vals['formula_source'] = self._txt(fila.get('ficha de origen'))
        avisos = [aviso] if aviso else []
        self._poner_ubicacion(fila, 'ubicacion accesorios', 'formula_location_id', vals, avisos)
        self._poner_ubicacion(fila, 'ubicacion motorizada', 'formula_location_motor_id', vals, avisos)
        sistema.write(vals)
        tocados['sistemas'].add(sistema.id)
        return ' '.join(avisos)

    def _cargar_caso(self, fila, tocados):
        sistema = self._sistema(fila.get('sistema'))
        nombre = self._txt(fila.get('caso'))
        if not nombre:
            raise UserError(_('Falta el nombre del caso.'))
        Caso = self.env['safra.formula.case']
        caso = Caso.search([('system_id', '=', sistema.id), ('name', '=', nombre)], limit=1)
        vals = {
            'system_id': sistema.id, 'name': nombre,
            'ancho': self._num(fila.get('ancho'), 0.0), 'alto': self._num(fila.get('alto'), 0.0),
            'cantidad': int(self._num(fila.get('cantidad'), 1)),
            'tela_id': self._tela(fila.get('tela')).id or False,
            'tela2_id': self._tela(fila.get('tela 2')).id or False,
            'attributes': self._txt(fila.get('atributos')) or False,
        }
        if caso.id not in tocados['casos']:
            if caso:
                caso.line_ids.unlink()
                caso.write(vals)
            else:
                caso = Caso.create(vals)
            tocados['casos'].add(caso.id)
        producto = self._producto(fila.get('producto esperado'), _('Producto esperado'))
        if producto:
            caso.write({'line_ids': [fields.Command.create({
                'product_id': producto.id, 'qty': self._num(fila.get('cantidad esperada'), 0.0),
                'cut_width': self._num(fila.get('ancho corte esperado'), 0.0),
                'cut_height': self._num(fila.get('alto corte esperado'), 0.0)})]})

    def _cargar_variable(self, fila, tocados):
        codigo = self._txt(fila.get('codigo'))
        formula = self._txt(fila.get('formula'))
        if not codigo or not formula:
            raise UserError(_('Faltan el código o la fórmula.'))
        alcance = 'especifica' if 'espec' in normalizar(fila.get('alcance')) or 'reempl' in normalizar(
            fila.get('alcance')) else self._opcion(fila.get('alcance'), ALCANCE_VARIABLE, _('El alcance'), 'global')
        sistemas = self._sistemas(fila.get('sistemas'))
        Var = self.env['safra.formula.variable'].with_context(active_test=False)
        variable = Var.search([('code', '=', codigo), ('scope', '=', alcance)]).filtered(
            lambda v: alcance == 'global' or v.system_ids == sistemas)[:1]
        vals = {'code': codigo, 'name': self._txt(fila.get('nombre')) or codigo, 'scope': alcance,
                'system_ids': [fields.Command.set(sistemas.ids)], 'formula': formula,
                'sequence': int(self._num(fila.get('secuencia'), 10)), 'active': self._bool(fila.get('activa'), True)}
        variable.write(vals) if variable else Var.create(vals)

    def _cargar_formula(self, fila, tocados):
        codigo = self._txt(fila.get('codigo')).upper()
        if not codigo:
            raise UserError(_('Falta el código.'))
        tipo = self._tipo_producto(fila.get('tipo de producto'))
        producto_txt = self._txt(fila.get('producto o formula de producto'))
        redondeo, decimales = self._redondeo(fila.get('redondeo'))
        desde = self._fecha(fila.get('vigente desde'))
        vals = {
            'code': codigo,
            'field_id': self._campo(fila.get('campo')).id,
            'name': self._txt(fila.get('nombre')) or codigo,
            'scope': self._alcance(fila.get('alcance')),
            'system_ids': [fields.Command.set(self._sistemas(fila.get('sistemas')).ids)],
            'sequence': int(self._num(fila.get('secuencia'), 10)),
            'condition': self._txt(fila.get('aplica si')) or False,
            'product_type': tipo,
            'product_id': self._producto(producto_txt, _('Producto')).id if tipo == 'fijo' else False,
            'product_expr': producto_txt if tipo not in ('fijo', 'validacion') else False,
            # En las validaciones la columna de producto lleva el mensaje.
            'validation_message': producto_txt if tipo == 'validacion' else False,
            'product_rep_id': self._producto(fila.get('producto representativo'),
                                             _('Producto representativo')).id or False,
            'qty_expr': self._txt(fila.get('formula de cantidad')) or '1',
            'uom_id': self._unidad(fila.get('unidad')).id or False,
            'rounding': redondeo, 'rounding_digits': decimales,
            'cut_qty_expr': self._txt(fila.get('cortes')) or False,
            'cut_width_expr': self._txt(fila.get('ancho de corte')) or False,
            'cut_height_expr': self._txt(fila.get('alto de corte')) or False,
            'print_width_expr': self._txt(fila.get('ancho estampado')) or False,
            'print_height_expr': self._txt(fila.get('alto estampado')) or False,
            'plant_note': self._txt(fila.get('nota de planta')) or False,
            'date_from': desde, 'date_to': self._fecha(fila.get('vigente hasta')),
            'source': self._txt(fila.get('ficha de origen')) or False,
            'active': self._bool(fila.get('activa'), True),
        }
        # Un archivo sin la columna (plantilla anterior) no borra la ubicación que ya tenga.
        avisos = []
        self._poner_ubicacion(fila, 'ubicacion de origen', 'location_id', vals, avisos)
        if tipo != 'validacion' and not producto_txt:
            raise UserError(_('Producto o fórmula de producto: está vacío.'))
        Formula = self.env['safra.formula'].with_context(active_test=False)
        formula = Formula.search([('code', '=', codigo), ('date_from', '=', desde)], limit=1)
        if formula:
            # Solo lo que cambió: así la versión sube únicamente si cambió el cálculo.
            cambios = {k: v for k, v in vals.items() if self._distinto(formula, k, v)}
            if cambios:
                formula.write(cambios)
        else:
            formula = Formula.create(vals)
        if formula.test_state == 'error':
            raise UserError(_('No pasa la prueba con los valores de prueba:\n%s') % formula.test_message)
        return ' '.join(avisos)

    @staticmethod
    def _distinto(registro, campo, valor):
        actual = registro[campo]
        if campo == 'system_ids':
            return set(actual.ids) != set(valor[0][2])
        if isinstance(actual, models.BaseModel):
            return actual.id != (valor or False)
        return (actual or False) != (valor or False)

    # ------------------------------------------------------------------ reporte
    @staticmethod
    def _html_reporte(reporte, guardado):
        titulo = _('Carga hecha') if guardado else _('Simulación (no se guardó nada)')
        filas = Markup('').join(Markup('<tr><td>%s</td><td class="text-end">%s</td><td class="text-end">%s</td></tr>') % (
            hoja, reporte['ok'].get(hoja, 0), sum(1 for r in reporte['rechazadas'] if r[0] == hoja))
            for hoja, _c in HOJAS if hoja not in reporte['faltan'])
        partes = [Markup('<h5>%s</h5><table class="table table-sm table-bordered w-auto"><thead><tr><th>%s</th>'
                         '<th>%s</th><th>%s</th></tr></thead><tbody>%s</tbody></table>') % (
            titulo, _('Hoja'), _('Aceptadas'), _('Rechazadas'), filas)]
        if reporte['faltan']:
            partes.append(Markup('<p class="text-muted">%s %s</p>') % (
                _('Hojas que no están en el archivo (no se tocan):'), ', '.join(reporte['faltan'])))
        if reporte['rechazadas']:
            partes.append(Markup('<h6>%s</h6><table class="table table-sm table-bordered"><thead><tr><th>%s</th>'
                                 '<th>%s</th><th>%s</th></tr></thead><tbody>%s</tbody></table>') % (
                _('Filas rechazadas'), _('Hoja'), _('Fila'), _('Motivo'),
                Markup('').join(Markup('<tr><td>%s</td><td>%s</td><td style="white-space:pre-wrap">%s</td></tr>') % r
                                for r in reporte['rechazadas'])))
        if reporte['avisos']:
            partes.append(Markup('<h6>%s</h6><ul>%s</ul>') % (_('Avisos'), Markup('').join(
                Markup('<li>%s %s: %s</li>') % (h, ('fila %s' % n) if n else '', a) for h, n, a in reporte['avisos'])))
        if not guardado:
            partes.append(Markup('<p><b>%s</b></p>') % _('Si está de acuerdo, pulse «Confirmar carga»: se guardan las '
                                                        'filas aceptadas; las rechazadas no.'))
        return Markup('').join(partes)

    # ------------------------------------------------------------------ exportación
    def _exportar(self):
        libro = openpyxl.Workbook()
        libro.remove(libro.active)
        negrita, fondo = Font(bold=True), PatternFill('solid', fgColor='DDEBF7')
        campos = self.env['safra.formula.field'].search([])
        datos = {
            'Campos': self._exportar_campos(campos),
            'Grupos': [[g.name, g.attribute or '', l.value, l.product_id.default_code or '']
                       for g in self.env['safra.component.group'].search([]) for l in g.line_ids],
            'Tablas': [[t.name, l.alto_desde or None, l.alto_hasta or None, l.ancho_desde or None,
                        l.ancho_hasta or None, l.value]
                       for t in self.env['safra.range.table'].search([]) for l in t.line_ids],
            'Sistemas': [[s.code, s.name, s.product_tmpl_id.default_code or '', s.formula_source or '',
                          self._nombre_ubicacion(s.formula_location_id),
                          self._nombre_ubicacion(s.formula_location_motor_id)]
                         + ['Sí' if c in s.formula_field_ids else '' for c in campos]
                         for s in self.env['safra.system'].search([])],
            'Valores de prueba': self._exportar_casos(),
            'Variables': [[v.code, v.name or '', dict(ALCANCE_VARIABLE)[v.scope], ', '.join(v.system_ids.mapped('code')),
                           v.sequence, v.formula, 'Sí' if v.active else 'No']
                          for v in self.env['safra.formula.variable'].search([])],
            'Fórmulas': self._exportar_formulas(),
        }
        for hoja, columnas in HOJAS:
            ws = libro.create_sheet(hoja)
            encabezados = columnas + ([c.code for c in campos] if hoja == 'Sistemas' else [])
            ws.append(encabezados)
            for celda in ws[1]:
                celda.font, celda.fill = negrita, fondo
            for fila in datos[hoja]:
                ws.append(fila)
            ws.freeze_panes = 'A2'
            for i, titulo in enumerate(encabezados, start=1):
                ws.column_dimensions[openpyxl.utils.get_column_letter(i)].width = max(12, min(len(titulo) + 4, 45))
        agregar_ayudas(libro, campos.mapped('code'))
        salida = io.BytesIO()
        libro.save(salida)
        return salida.getvalue()

    @staticmethod
    def _exportar_campos(campos):
        etapas, tipos = dict(ETAPAS), dict(campos.env['stock.move']._fields['safra_tipo_pieza'].selection)
        return [[c.code, c.name, c.description or '', c.uom_text or '', c.sequence, etapas.get(c.safra_etapa, ''),
                 tipos.get(c.tipo_pieza, ''), 'Sí' if c.en_orden_corte else 'No',
                 SafraFormulaImport._nombre_ubicacion(c.location_id), 'Sí' if c.active else 'No']
                for c in campos.with_context(active_test=False).search([])]

    def _exportar_casos(self):
        filas = []
        for caso in self.env['safra.formula.case'].search([]):
            base = [caso.system_id.code, caso.name, caso.ancho, caso.alto, caso.cantidad,
                    caso.tela_id.product_tmpl_id.default_code or '', caso.tela2_id.product_tmpl_id.default_code or '',
                    caso.attributes or '']
            for linea in caso.line_ids or [None]:
                filas.append(base + ([linea.product_id.default_code, linea.qty, linea.cut_width or None,
                                      linea.cut_height or None] if linea else ['', None, None, None]))
        return filas

    def _exportar_formulas(self):
        alcance, tipos, redondeo = dict(ALCANCE), dict(TIPO_PRODUCTO), dict(REDONDEO)
        filas = []
        for f in self.env['safra.formula'].with_context(active_test=False).search([]):
            filas.append([
                f.code, f.field_id.code, f.name, alcance[f.scope], ', '.join(f.system_ids.mapped('code')), f.sequence,
                f.condition or '', tipos[f.product_type],
                f.product_id.default_code if f.product_type == 'fijo' else (
                    f.validation_message if f.product_type == 'validacion' else f.product_expr) or '',
                f.product_rep_id.default_code or '', f.qty_expr or '', f.uom_id.name or '',
                '%s decimales' % f.rounding_digits if f.rounding == 'decimales' else redondeo[f.rounding],
                f.cut_qty_expr or '', f.cut_width_expr or '', f.cut_height_expr or '', f.print_width_expr or '',
                f.print_height_expr or '', f.plant_note or '', self._nombre_ubicacion(f.location_id),
                f.date_from or None, f.date_to or None,
                f.source or '', 'Sí' if f.active else 'No'])
        return filas
