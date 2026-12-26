# -*- coding: utf-8 -*-
"""Sprint 2.1 (tarea 13101): listas de precio base del cotizador.

Guía de Laura «Safra – Guía de la plantilla de precios para desarrollo
(Sprint 2)», 5-nov, y archivo de Safra «Plantilla_Listas_Precio_031126»:

- Lista de precio base por sistema, tela y color, con vigencia mensual por
  código mes-año (112026 = noviembre 2026). El 2.1 calcula el precio básico:
  cantidad cobrada (área con el cobro mínimo del sistema, ml o unidad) ×
  precio de la tela; con varias telas se cobra la más cara.
- Variables de precio (reunión del 5-nov, min 7:28 y 13:28 de la
  grabación): cada sistema trae sus variables con su precio. El cálculo de
  las variables, los descuentos y el desglose están en safra_precio_calculo.py.
"""
import logging
import re
import unicodedata
from collections import Counter

from datetime import date

from dateutil.relativedelta import relativedelta

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import test_python_expr

from .fields_vacio import FloatVacio, IntegerVacio
from .safra_panel import _ASIGNA_RESULT, _mensaje_amigable, evaluar_formula


_logger = logging.getLogger(__name__)

MESES = ('ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic')

# Guía del Sprint 2 (fórmula general): el precio de lista sale de la tela
# más el recargo del perfil (m2_base) o un % sobre la tela (pct_base); el
# descuento se aplica a ese precio; el bolsillo (m2_tela) se cobra a la tela
# con descuento; los recargos % van sobre la persiana con descuento y los
# adicionales se suman al final.
FORMAS_COBRO = [
    ('unidad', 'Por unidad'),
    ('ml_ancho', 'Por ml de ancho'),
    ('ml_alto', 'Por ml de alto'),
    ('m2', 'Por m²'),
    ('m2_base', 'Sumado al precio de lista (por m² o ml cobrado)'),
    ('m2_tela', 'Por m² al precio de la tela con descuento'),
    ('pct_persiana', '% sobre la persiana'),
    ('pct_base', '% sobre el precio base'),
    ('pct_motor', '% sobre el motor'),
]
# 19-nov: qué significa cada forma de cobro, en pantalla debajo del campo.
# (qué cobra, ejemplo). La cantidad puede cambiarla la fórmula de cantidad.
FORMAS_COBRO_AYUDA = {
    'unidad': ('El Valor una vez por persiana que tenga la opción. Lleva el descuento de la opción '
               'o el del accesorio (mes, cliente, fin de colección: el mayor).',
               'Motor $500.000 con 17 % → $415.000.'),
    'ml_ancho': ('El Valor por cada metro de ancho de la persiana. Lleva el descuento de la opción '
                 'o el del accesorio.',
                 'Cenefa PVC $25.000/ml en 2,40 m de ancho → $60.000.'),
    'ml_alto': ('El Valor por cada metro de alto de la persiana. Lleva el descuento de la opción o '
                'el del accesorio.',
                'Cover Light 1 lateral $22.000/ml en 2,00 m de alto → $44.000.'),
    'm2': ('El Valor por cada m² de la persiana (ancho × alto reales, sin mínimos). Lleva el '
           'descuento de la opción o el del accesorio.',
           'Estampado $36.200/m² en 2 × 2 m → $144.800.'),
    'm2_base': ('Se suma al precio de la tela por cada m² (o ml, o unidad) que se cobra de ella, con '
                'los mínimos del sistema, y forma el precio de lista: lleva el mismo descuento de la '
                'tela (cliente, mes o fin de colección).',
                'Perfil de lujo $3.600/m² en 4 m² cobrados → +$14.400 al precio de lista; con el 26 % '
                'del mes queda en $10.656.'),
    'm2_tela': ('Los m² que dé la fórmula de cantidad, al precio de la tela ya con su descuento. '
                'Es el bolsillo.',
                'Bolsillo de 8 cm en 2 m de ancho: 2 × 0,08 × 2 = 0,32 m² × precio de la tela con '
                'descuento.'),
    'pct_persiana': ('Un % (el Valor es el porcentaje) sobre la persiana ya con descuento, más el '
                     'bolsillo. No lleva descuento.',
                     'Recargo por tubo 15 % sobre $500.000 → $75.000.'),
    'pct_base': ('Un % (el Valor es el porcentaje) sobre el precio de lista de la tela; se suma a la '
                 'lista y lleva el mismo descuento de la tela.',
                 'Profundidad de onda 7 % sobre $400.000 → +$28.000 al precio de lista.'),
    'pct_motor': ('Un % (el Valor es el porcentaje) sobre el motor de la persiana, ya con su '
                  'descuento.',
                  'Motor ensamblado 15 % sobre $415.000 → $62.250.'),
}

# Formas que forman el precio de lista de la persiana (llevan el descuento
# del cliente o del mes) y las que son porcentajes.
FORMAS_BASE = ('m2_base', 'pct_base')
FORMAS_PCT = ('pct_persiana', 'pct_base', 'pct_motor')


def codigo_vigencia(fecha):
    """Código mes-año de una fecha: noviembre de 2026 → '112026'."""
    return '%02d%04d' % (fecha.month, fecha.year)


def orden_vigencia(codigo):
    """'112026' → 202611 (para ordenar y comparar); 0 si no es válido."""
    codigo = (codigo or '').strip()
    if not re.fullmatch(r'\d{6}', codigo):
        return 0
    mes, anio = int(codigo[:2]), int(codigo[2:])
    if not 1 <= mes <= 12 or anio < 2000:
        return 0
    return anio * 100 + mes


def nombre_vigencia(codigo):
    """'112026' → 'nov 2026'; '' si no es válido."""
    orden = orden_vigencia(codigo)
    return ('%s %d' % (MESES[orden % 100 - 1], orden // 100)) if orden else ''


# La vigencia es un rango de fechas (Desde y, si se
# quiere, Hasta), no un mes. El orden de una fila es su Desde como AAAAMMDD.
def dia_vigencia(fecha):
    """date → AAAAMMDD (para comparar con vigencia_orden)."""
    return fecha.year * 10000 + fecha.month * 100 + fecha.day if fecha else 0


def desde_codigo(codigo):
    """'112026' → date(2026, 11, 1); None si no es válido."""
    orden = orden_vigencia(codigo)
    return date(orden // 100, orden % 100, 1) if orden else None


def nombre_rango(desde, hasta):
    """El rango de una vigencia para las pantallas: «01/11/2026 → 31/10/2027»
    o, sin Hasta, «desde 01/11/2026»."""
    if not desde:
        return ''
    if hasta:
        return '%s → %s' % (desde.strftime('%d/%m/%Y'), hasta.strftime('%d/%m/%Y'))
    return 'desde %s' % desde.strftime('%d/%m/%Y')


def revisar_formula(codigo, que):
    """Error de sintaxis de una fórmula de precio (una expresión o un bloque
    que asigna `result`), dicho para el funcional."""
    codigo = (codigo or '').strip()
    if not codigo:
        return
    error = test_python_expr(codigo, mode='eval') and test_python_expr(codigo, mode='exec')
    if error:
        raise ValidationError('Revise %s: %s' % (que, error))


def revisar_formula_precio(env, codigo, que):
    """Revisión al guardar de una condición o cantidad de precio, como las
    condiciones de Validaciones: escritura, `result` en las de varias líneas
    y variables que no existen (se prueba con una persiana vacía; los demás
    errores dependen de los datos y salen en el desglose del portal)."""
    revisar_formula(codigo, que)
    codigo = (codigo or '').strip()
    if not codigo:
        return
    if test_python_expr(codigo, mode='eval') and not _ASIGNA_RESULT.search(codigo):
        raise ValidationError('Revise %s: una fórmula de varias líneas debe terminar asignando '
                              '«result» (p. ej. result = 2 * alto).' % que)
    ctx = env['safra.quote.line'].sudo()._contexto_ejemplo_precio()
    try:
        evaluar_formula(codigo, ctx)
    except Exception as e:  # noqa: BLE001 — solo interesa la variable que no existe
        texto = str(e.args[0] if e.args else e)
        if re.search(r"name '\w+' is not defined", texto):
            raise ValidationError('Revise %s: %s' % (que, _mensaje_amigable(texto.split(' while evaluating')[0])))


def normalizar(texto):
    """Minúsculas, sin tildes y con coma decimal como punto."""
    texto = unicodedata.normalize('NFKD', str(texto or '')).encode('ascii', 'ignore').decode()
    return ' %s ' % re.sub(r'\s+', ' ', texto.lower().replace(',', '.')).strip()


class SafraHistorialImportacion(models.AbstractModel):
    """Revisión 17-nov: los precios y descuentos se cargan importando Excel, y
    la importación de Odoo apaga el historial salvo que se marque «Registrar
    historial durante la importación» (solo en modo desarrollador). En estas
    listas cada cambio debe quedar en el historial (tarea 13416, punto 1)."""
    _name = 'safra.historial.importacion'
    _description = 'Historial también al importar'

    @api.model
    def load(self, fields, data):
        if self.env.context.get('import_file'):
            self = self.with_context(tracking_disable=False)
        return super().load(fields, data)


class SafraVigenciaMixin(models.AbstractModel):
    _name = 'safra.vigencia.mixin'
    _description = 'Vigencia por rango de fechas'

    def _vigencia_actual(self):
        return codigo_vigencia(self.env['safra.quote']._hoy_colombia())

    # La vigencia va por fechas. «vigencia» (mes-año
    # de Desde) se llena sola y se sigue aceptando al importar archivos con
    # el código: llena Desde con el primer día del mes.
    vigencia = fields.Char(
        string='Mes de inicio', size=6, required=True, index=True,
        default=lambda self: self._vigencia_actual(),
        help='Mes y año en que empieza la vigencia (código mes-año: 112026 = noviembre de 2026). Se '
             'llena solo con «Desde». En un archivo para importar sin «Desde», pone Desde en el '
             'primer día de ese mes.')
    fecha_desde = fields.Date(
        string='Desde', index=True, copy=False,
        help='Desde qué día rige el precio.')
    fecha_hasta = fields.Date(
        string='Hasta', copy=False,
        help='Hasta qué día rige el precio (incluido). Vacío: hasta que haya una vigencia más nueva. '
             'Se cobra la vigencia más reciente que cubre la fecha de la cotización; si ninguna la '
             'cubre, la siguiente (p. ej. una cargada antes de tiempo).')
    vigencia_orden = fields.Integer(
        string='Orden de vigencia', compute='_compute_vigencia', store=True, index=True)
    vigencia_nombre = fields.Char(string='Vigencia', compute='_compute_vigencia', store=True)

    @api.depends('fecha_desde', 'fecha_hasta')
    def _compute_vigencia(self):
        for rec in self:
            rec.vigencia_orden = dia_vigencia(rec.fecha_desde)
            rec.vigencia_nombre = nombre_rango(rec.fecha_desde, rec.fecha_hasta)

    @api.model
    def _vals_vigencia(self, vals, crear=False):
        """Desde y el código mes-año van juntos: con Desde se pone el código;
        con solo el código (archivos y llamadas de antes), Desde es el primer
        día de ese mes. Al crear sin ninguno, el mes actual."""
        vals = dict(vals)
        if vals.get('fecha_desde'):
            vals['vigencia'] = codigo_vigencia(fields.Date.to_date(vals['fecha_desde']))
        elif vals.get('vigencia') and (crear or 'fecha_desde' not in vals):
            desde = desde_codigo(str(vals['vigencia']).strip())
            if desde:
                vals['vigencia'] = str(vals['vigencia']).strip()
                vals['fecha_desde'] = desde
        elif crear:
            vals['vigencia'] = vals.get('vigencia') or self._vigencia_actual()
            vals['fecha_desde'] = desde_codigo(vals['vigencia'])
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._vals_vigencia(v, crear=True) for v in vals_list])

    def write(self, vals):
        if 'fecha_desde' in vals or 'vigencia' in vals:
            vals = self._vals_vigencia(vals)
        return super().write(vals)

    @api.model
    def _dominio_vigente(self, fecha):
        """Las filas que cubren `fecha`: Desde hasta ese día y Hasta vacío o
        desde ese día."""
        return [('vigencia_orden', '<=', dia_vigencia(fecha)), '|', ('fecha_hasta', '=', False),
                ('fecha_hasta', '>=', fecha)]

    def _cubre(self, fecha):
        self.ensure_one()
        return self.vigencia_orden <= dia_vigencia(fecha) and (not self.fecha_hasta or self.fecha_hasta >= fecha)

    @api.constrains('fecha_desde', 'fecha_hasta')
    def _check_fechas_vigencia(self):
        for rec in self:
            if not rec.fecha_desde:
                raise ValidationError('Falta la fecha «Desde» de la vigencia.')
            if rec.fecha_hasta and rec.fecha_hasta < rec.fecha_desde:
                raise ValidationError('La vigencia termina (%s) antes de empezar (%s).' % (
                    rec.fecha_hasta.strftime('%d/%m/%Y'), rec.fecha_desde.strftime('%d/%m/%Y')))

    @api.model
    def _vigencias_a_fechas(self):
        """Una vez por base: las filas que traían solo el
        código mes-año quedan con Desde = el primer día del mes y Hasta vacío
        (rigen igual que antes: hasta que haya una más nueva)."""
        self.env.flush_all()
        tabla = self._table
        self.env.cr.execute("""
            UPDATE %s SET fecha_desde = make_date(substr(vigencia, 3, 4)::int, substr(vigencia, 1, 2)::int, 1)
             WHERE fecha_desde IS NULL AND vigencia ~ '^(0[1-9]|1[0-2])[0-9]{4}$'""" % tabla)
        self.env.invalidate_all()
        filas = self.with_context(active_test=False).search([])
        filas.modified(['fecha_desde'])
        self.env.flush_all()
        return True

    @api.constrains('vigencia')
    def _check_vigencia(self):
        for rec in self:
            if not orden_vigencia(rec.vigencia):
                raise ValidationError(
                    'La vigencia «%s» no es válida: use el código mes-año de 6 dígitos, '
                    'por ejemplo 112026 para noviembre de 2026.' % (rec.vigencia or ''))


class SafraPrecioBase(models.Model):
    _name = 'safra.precio.base'
    # Tarea 13416, punto 1: trazabilidad de los cambios de precio y descuento.
    _inherit = ['safra.vigencia.mixin', 'mail.thread', 'safra.historial.importacion']
    _description = 'Lista de precio base (sistema, tela y color)'
    _order = 'system_id, vigencia_orden desc, fabric_id, color_id'

    system_id = fields.Many2one('safra.system', string='Sistema', required=True,
                                ondelete='cascade', index=True)
    fabric_id = fields.Many2one(
        'safra.fabric', string='Tela / referencia', ondelete='cascade', index=True,
        domain="[('id', 'in', telas_sistema_ids)]",
        help='Solo las telas asociadas al sistema (Referencias / Telas › Sistemas), las mismas '
             'que ofrece el portal. Vacío: precio del sistema sin tela (rieles armados, accesorios).')
    telas_sistema_ids = fields.Many2many(
        'safra.fabric', compute='_compute_telas_sistema_ids', string='Telas del sistema')
    color_id = fields.Many2one(
        'safra.fabric.color', string='Color', ondelete='cascade',
        domain="[('fabric_id', '=', fabric_id)]",
        help='Vacío: el precio aplica a todos los colores de la tela. Un color con '
             'precio propio manda sobre «todos».')
    # Reunión 20-nov (ajuste 9): en los 2 en 1 la combinación de dos telas
    # puede tener su propio precio (p. ej. Ebony 2.5 con Sheer Screen).
    fabric2_id = fields.Many2one(
        'safra.fabric', string='Combinada con', ondelete='cascade', index=True,
        domain="[('id', 'in', telas_sistema_ids)]",
        help='2 en 1: la otra tela de la combinación. La fila es el precio de las dos telas juntas '
             'por toda el área (cantidad cobrada × precio), sin importar cuál va en cada espacio. '
             'Sin combinación en la lista, cada tela se cobra con su propio precio. Vacío: precio '
             'de una sola tela.')
    color2_id = fields.Many2one(
        'safra.fabric.color', string='Color combinado', ondelete='cascade',
        domain="[('fabric_id', '=', fabric2_id)]",
        help='Vacío: todos los colores de la tela combinada.')
    ancho_rollo = fields.Float(
        string='Ancho rollo (m)', compute='_compute_ancho_rollo', digits=(6, 2),
        help='U_Ancho del producto del color (el mayor de los colores si el precio '
             'es para todos).')
    precio = fields.Float(
        string='Precio', digits=(12, 0), required=True, aggregator=False, tracking=True,
        help='Precio de lista por la unidad de cobro del sistema (m², ml o unidad), '
             'antes de IVA y de descuentos.')
    # Por qué se cambió el precio (queda también en el historial).
    comentario = fields.Text(
        string='Comentario de actualización', tracking=True, copy=False,
        help='Motivo o nota del último cambio del precio (p. ej. «Alza de proveedor»). Se puede '
             'llenar al importar la lista. «Preparar vigencia» no lo copia.')
    unidad_cobro = fields.Selection(related='system_id.unidad_cobro', string='Se cobra por')
    active = fields.Boolean(default=True, tracking=True)

    @api.model
    def _color_de_la_tela(self, vals, tela, campo='color_id'):
        if vals.get(campo) and tela:
            color = self.env['safra.fabric.color'].browse(vals[campo])._de_las_telas(tela)
            vals[campo] = color.id

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._color_de_la_tela(vals, self.env['safra.fabric'].browse(vals.get('fabric_id') or []))
            self._color_de_la_tela(vals, self.env['safra.fabric'].browse(vals.get('fabric2_id') or []), 'color2_id')
        if not self.env.context.get('import_file'):
            return super().create(vals_list)
        # Al importar un Excel sin la columna id (armado a mano o desde otra
        # lista), la fila que ya existe en la vigencia (p. ej. en 0, de
        # «Preparar vigencia») se actualiza en lugar de chocar con ella.
        filas, nuevos = [], []
        for vals in vals_list:
            desde = self._vals_vigencia(vals, crear=True)['fecha_desde']
            fila = self.with_context(active_test=False).search([
                ('system_id', '=', vals.get('system_id')), ('fabric_id', '=', vals.get('fabric_id') or False),
                ('color_id', '=', vals.get('color_id') or False),
                ('fabric2_id', '=', vals.get('fabric2_id') or False),
                ('color2_id', '=', vals.get('color2_id') or False),
                ('fecha_desde', '=', desde)], limit=1)
            if fila and vals.get('system_id'):
                fila.write(dict({k: v for k, v in vals.items() if k in ('precio', 'comentario', 'fecha_hasta')},
                                active=True))
                filas.append(fila)
            else:
                filas.append(len(nuevos))
                nuevos.append(vals)
        creados = super().create(nuevos)
        return self.browse([f.id if isinstance(f, models.BaseModel) else creados[f].id for f in filas])

    @api.model
    def _vigencias_por_fechas(self):
        """Una vez por base: la lista base y Variables
        por sistema pasan del código mes-año a Desde (el primer día del mes,
        Hasta vacío) y las plantillas de exportar llevan Desde y Hasta en vez
        del código."""
        for modelo in ('safra.precio.base', 'safra.precio.variable.linea'):
            self.env[modelo].sudo()._vigencias_a_fechas()
        for xmlid in ('exportar_precio_base', 'exportar_variable_linea'):
            plantilla = self.env.ref('website_quotes_safra.%s' % xmlid, raise_if_not_found=False)
            if not plantilla:
                continue
            nombres = plantilla.export_fields.mapped('name')
            if 'fecha_desde' in nombres:
                continue
            pos = nombres.index('vigencia') if 'vigencia' in nombres else len(nombres)
            nombres[pos:pos + 1] = ['fecha_desde', 'fecha_hasta']
            plantilla.export_fields = [(5, 0, 0)] + [(0, 0, {'name': n}) for n in nombres]
        return True

    @api.model
    def _plantilla_con_comentario(self):
        """Una vez por base: la plantilla «Lista de
        precio base (para importar)» lleva el comentario de actualización."""
        plantilla = self.env.ref('website_quotes_safra.exportar_precio_base', raise_if_not_found=False)
        if plantilla and 'comentario' not in plantilla.export_fields.mapped('name'):
            plantilla.export_fields = [(0, 0, {'name': 'comentario'})]
        return True

    def write(self, vals):
        if (vals.get('color_id') or vals.get('color2_id')) and len(self) == 1:
            vals = dict(vals)
            tela = self.env['safra.fabric'].browse(vals['fabric_id']) if 'fabric_id' in vals else self.fabric_id
            self._color_de_la_tela(vals, tela)
            tela2 = self.env['safra.fabric'].browse(vals['fabric2_id']) if 'fabric2_id' in vals else self.fabric2_id
            self._color_de_la_tela(vals, tela2, 'color2_id')
        return super().write(vals)

    @api.depends('system_id', 'fabric_id', 'color_id', 'fabric2_id', 'color2_id', 'fecha_desde', 'fecha_hasta')
    def _compute_display_name(self):
        for rec in self:
            tela = rec.fabric_id.name or 'Sin tela'
            if rec.fabric2_id:
                tela = '%s + %s' % (tela, ' '.join(p for p in (rec.fabric2_id.name, rec.color2_id.name) if p))
            rec.display_name = ' · '.join(p for p in (
                rec.system_id.name, tela, rec.color_id.name, rec.vigencia_nombre) if p)

    def _nombre_telas(self):
        """«Ebony 2.5 + Sheer Screen Blanco»: la tela de la fila y, si es una
        combinación, la otra."""
        self.ensure_one()
        uno = ' '.join(p for p in (self.fabric_id.name, self.color_id.name) if p)
        if not self.fabric2_id:
            return uno
        return '%s + %s' % (uno, ' '.join(p for p in (self.fabric2_id.name, self.color2_id.name) if p))

    @api.depends('system_id')
    def _compute_telas_sistema_ids(self):
        for rec in self:
            # En la pestaña del sistema la fila nueva cuelga del sistema en
            # edición (NewId): se buscan las telas del sistema guardado.
            sistema = rec.system_id._origin
            rec.telas_sistema_ids = sistema._telas_precio() if sistema else False

    @api.constrains('system_id', 'fabric_id', 'fabric2_id', 'color2_id')
    def _check_tela_del_sistema(self):
        for rec in self.filtered('fabric2_id'):
            if not rec.fabric_id:
                raise ValidationError('La combinación necesita las dos telas: elija también la Tela / '
                                      'referencia (%s).' % rec.fabric2_id.name)
            if rec.fabric2_id not in rec.system_id._telas_precio():
                raise ValidationError(
                    'La tela «%s» no está asociada al sistema %s.' % (rec.fabric2_id.name, rec.system_id.name))
            if rec.color2_id and rec.color2_id.fabric_id != rec.fabric2_id:
                raise ValidationError('El color %s no es de la tela %s.' % (rec.color2_id.name, rec.fabric2_id.name))
        for rec in self.filtered('fabric_id'):
            if rec.fabric_id not in rec.system_id._telas_precio():
                raise ValidationError(
                    'La tela «%s» no está asociada al sistema %s. Asóciela en Cotizador Safra › '
                    'Referencias / Telas (campo Sistemas) o deje la tela vacía para el precio '
                    'del sistema.' % (rec.fabric_id.name, rec.system_id.name))

    @api.depends('fabric_id', 'color_id')
    def _compute_ancho_rollo(self):
        for rec in self:
            colores = rec.color_id or rec.fabric_id.color_ids
            rec.ancho_rollo = max(colores.mapped('product_tmpl_id.safra_u_ancho') or [0.0])

    @api.onchange('fabric_id', 'fabric2_id')
    def _onchange_fabric_id(self):
        if self.color_id and self.color_id.fabric_id != self.fabric_id:
            self.color_id = False
        if self.color2_id and self.color2_id.fabric_id != self.fabric2_id:
            self.color2_id = False

    @api.constrains('system_id', 'fabric_id', 'color_id', 'fabric2_id', 'color2_id', 'fecha_desde', 'active')
    def _check_unico(self):
        for rec in self.filtered('active'):
            if rec.color_id and rec.color_id.fabric_id != rec.fabric_id:
                raise ValidationError('El color %s no es de la tela %s.'
                                      % (rec.color_id.name, rec.fabric_id.name or ''))
            if self.search_count([
                    ('id', '!=', rec.id), ('system_id', '=', rec.system_id.id),
                    ('fabric_id', '=', rec.fabric_id.id), ('color_id', '=', rec.color_id.id),
                    ('fabric2_id', '=', rec.fabric2_id.id), ('color2_id', '=', rec.color2_id.id),
                    ('fecha_desde', '=', rec.fecha_desde)]):
                raise ValidationError(
                    'Ya hay un precio de %s que empieza el mismo día.' % rec.display_name)

    # ------------------------------------------------------------------
    # Cálculo del 2.1
    # ------------------------------------------------------------------

    @api.model
    def _precio_vigente(self, system, fabric, color, fecha):
        """Fila de precio que rige en `fecha`: la vigencia más reciente que no
        sea posterior al mes de la fecha (reunión 20-nov, ajuste 15: si no hay
        ninguna, la siguiente más cercana, p. ej. la del mes siguiente que se
        cargó antes de tiempo); en ella, la del color manda sobre «todos los
        colores». Sin fila de la tela, la del sistema sin tela."""
        hoy = dia_vigencia(fecha)
        for tela in ([fabric] if fabric else []) + [self.env['safra.fabric']]:
            # Un precio en 0 es una fila por diligenciar (las crea «Preparar
            # vigencia»): no cuenta como precio.
            dominio = [('system_id', '=', system.id), ('fabric_id', '=', tela.id or False), ('precio', '>', 0),
                       ('fabric2_id', '=', False)]
            if tela:
                dominio.append(('color_id', 'in', [color.id, False] if color else [False]))
            # La vigencia que cubre la fecha (Desde y Hasta).
            filas = self.search(dominio + self._dominio_vigente(fecha), order='vigencia_orden desc') \
                or self.search(dominio + [('vigencia_orden', '>', hoy)], order='vigencia_orden asc')
            if filas:
                filas = filas.filtered(lambda f: f.vigencia_orden == filas[0].vigencia_orden)
                return filas.filtered('color_id')[:1] or filas[:1]
        return self.browse()

    @api.model
    def _precio_combinacion(self, system, telas, fecha):
        """Reunión 20-nov (ajuste 9): la fila de la lista con el precio de la
        combinación de las dos primeras telas de la persiana (en cualquier
        orden), con la misma regla de vigencia que una tela sola; la del color
        manda sobre «todos los colores». Vacío si no hay."""
        if len(telas) < 2 or not telas[0][0] or not telas[1][0]:
            return self.browse()
        candidatas = self.browse()
        for (f1, c1), (f2, c2) in ((telas[0], telas[1]), (telas[1], telas[0])):
            dominio = [('system_id', '=', system.id), ('precio', '>', 0),
                       ('fabric_id', '=', f1.id), ('color_id', 'in', [c1.id, False] if c1 else [False]),
                       ('fabric2_id', '=', f2.id), ('color2_id', 'in', [c2.id, False] if c2 else [False])]
            candidatas |= self.search(dominio)
        if not candidatas:
            return candidatas
        pasadas = candidatas.filtered(lambda f: f._cubre(fecha))
        futuras = candidatas.filtered(lambda f: f.vigencia_orden > dia_vigencia(fecha))
        if pasadas:
            orden = max(pasadas.mapped('vigencia_orden'))
        elif futuras:
            orden = min(futuras.mapped('vigencia_orden'))
        else:
            return self.browse()
        filas = (pasadas or futuras).filtered(lambda f: f.vigencia_orden == orden)
        return filas.sorted(lambda f: (not f.color_id, not f.color2_id))[:1]

    @api.model
    def calcular(self, system, ancho, alto, telas, fecha=None):
        """Precio básico de una persiana (sprint 2.1): cantidad cobrada ×
        precio de la tela más cara. `telas`: [(safra.fabric, safra.fabric.color)].
        Devuelve un diccionario con el precio y el detalle para el portal; sin
        precio vigente para alguna tela, el precio es 0 y `faltan` dice cuáles."""
        fecha = fecha or self.env['safra.quote']._hoy_colombia()
        cantidad = system._cantidad_cobrada(ancho, alto)
        telas = [(f, c) for f, c in (telas or []) if f] or [(self.env['safra.fabric'],
                                                            self.env['safra.fabric.color'])]
        # Hallazgos R-080/R-084 (Safra): el sistema sin campo Referencia y sin
        # lista base propia (rieles armados, motor ensamblado) se cobra por
        # sus opciones (Tipo de Riel…) aunque no tenga «Sin precio de tela».
        if system.cobro_sin_tela or (system._sin_tela() and not system.precio_base_ids):
            return {'cantidad': cantidad, 'precio': 0, 'precio_unitario': 0, 'fila': self.browse(), 'tramos': [],
                    'unidad': dict(system._fields['unidad_cobro'].selection).get(system.unidad_cobro or 'm2'),
                    'tela': '', 'vigencia': '', 'faltan': [], 'faltan_telas': [], 'sin_tela': True,
                    'detalle': 'Sin precio de tela: se cobra por sus opciones.'}
        combinada = self._precio_combinacion(system, telas, fecha)
        if combinada:
            # La combinación cobra toda el área con su precio.
            res = {'cantidad': cantidad, 'precio': round(cantidad * combinada.precio),
                   'precio_unitario': combinada.precio, 'fila': combinada, 'tramos': [(combinada, cantidad)],
                   'unidad': dict(system._fields['unidad_cobro'].selection).get(system.unidad_cobro or 'm2'),
                   'tela': combinada._nombre_telas(), 'vigencia': combinada.vigencia_nombre, 'faltan': []}
            simbolo = {'m2': 'm²', 'ml_ancho': 'ml', 'ml_alto': 'ml'}.get(system.unidad_cobro or 'm2', 'und')
            res['detalle'] = '%s %s × $ %s (%s) · lista %s' % (
                ('%.2f' % cantidad).replace('.', ','), simbolo, '{:,.0f}'.format(combinada.precio).replace(',', '.'),
                res['tela'], combinada.vigencia_nombre)
            return res
        filas, faltan, faltan_telas = [], [], []
        # En los 2 en 1 (cada tela con su precio), la tela sin precio se cobra
        # en 0 y la otra con el suyo, en vez de dejar toda la persiana en 0.
        suma = system.cobro_telas == 'suma' and len(telas) > 1
        sin_precio = []
        for indice, (fabric, color) in enumerate(telas):
            fila = self._precio_vigente(system, fabric, color, fecha)
            # Safra (1-dic): en los 2 en 1, la tela sin precio propio en el
            # sistema se busca en el sistema de su subsistema.
            otro = system._sistema_de_tela(indice) if fabric and (not fila or not fila.fabric_id) else None
            if otro:
                fila = self._precio_vigente(otro, fabric, color, fecha).filtered('fabric_id') or fila
            if fila:
                filas.append(fila)
            else:
                faltan.append(('%s %s' % (fabric.name, color.name or '')).strip() if fabric
                              else system.name)
                if fabric:
                    faltan_telas.append(fabric.id)
                if suma and fabric:
                    sin_precio.append(len(filas))
                    filas.append(self.new({'system_id': system.id, 'fabric_id': fabric.id,
                                           'color_id': color.id or False, 'precio': 0}))
        if suma and len(sin_precio) < len(filas):
            # Alguna tela tiene precio: se cobra; las demás quedan en 0 y el
            # portal muestra $0 junto a su Referencia.
            sin_precio_txt = ', '.join(faltan)
            faltan = []
        else:
            filas = [f for i, f in enumerate(filas) if i not in sin_precio]
            sin_precio_txt = ''
        unidad = dict(system._fields['unidad_cobro'].selection).get(system.unidad_cobro or 'm2')
        res = {'cantidad': cantidad, 'unidad': unidad, 'precio': 0, 'precio_unitario': 0,
               'tela': '', 'vigencia': '', 'faltan': faltan, 'faltan_telas': faltan_telas, 'detalle': '',
               'fila': self.browse()}
        if faltan or not filas:
            res['detalle'] = 'Sin precio vigente para %s.' % ', '.join(faltan)
            return res
        fila = max(filas, key=lambda f: f.precio)
        simbolo = {'m2': 'm²', 'ml_ancho': 'ml', 'ml_alto': 'ml'}.get(system.unidad_cobro or 'm2', 'und')
        # Reunión 13-nov: en los 2 en 1 cada tela se cobra con su precio por
        # el área de su subsistema; en los demás, la tela más cara.
        tramos = system._tramos_telas(cantidad, filas)
        res.update({
            'fila': fila,
            'tramos': tramos,
            'precio': round(sum(q * f.precio for f, q in tramos)),
            'precio_unitario': fila.precio,
            'tela': ' '.join(p for p in (fila.fabric_id.name, fila.color_id.name) if p),
            'vigencia': fila.vigencia_nombre,
        })
        if len(tramos) > 1:
            res['tela'] = ' + '.join(' '.join(p for p in (f.fabric_id.name, f.color_id.name) if p)
                                     for f, _q in tramos)
            res['detalle'] = '%s · lista %s' % (' + '.join(
                '%s %s × $ %s' % (('%.2f' % q).replace('.', ','), simbolo,
                                  '{:,.0f}'.format(f.precio).replace(',', '.')) for f, q in tramos),
                fila.vigencia_nombre)
            if sin_precio_txt:
                res['detalle'] += ' · sin precio vigente para %s (en 0)' % sin_precio_txt
            return res
        res['detalle'] = '%s %s × $ %s%s · lista %s' % (
            ('%.2f' % cantidad).replace('.', ','), simbolo, '{:,.0f}'.format(fila.precio).replace(',', '.'),
            (' (%s)' % res['tela']) if len(telas) > 1 and res['tela'] else '', fila.vigencia_nombre)
        return res


class SafraPrecioVariable(models.Model):
    _name = 'safra.precio.variable'
    _description = 'Variable de precio (catálogo)'
    _order = 'sequence, name'

    _code_uniq = models.Constraint('UNIQUE(code)', 'El código de la variable debe ser único.')

    sequence = fields.Integer(default=10)
    code = fields.Char(string='Código', required=True)
    name = fields.Char(string='Variable', required=True)
    tipo = fields.Selection([('adicional', 'Adicional'), ('recargo', 'Recargo')],
                            string='Tipo', required=True, default='adicional',
                            help='Solo informativo (cómo la llama la plantilla de Safra). Lo que '
                                 'decide cómo y en qué paso del precio se cobra es «Se cobra».')
    forma_cobro = fields.Selection(
        FORMAS_COBRO, string='Se cobra', required=True, default='unidad',
        help='Cómo se cobra y en qué paso del precio entra: «Sumado al precio de lista» y «% sobre '
             'el precio base» forman el precio de lista (llevan el descuento del cliente o del mes); '
             '«Por m² al precio de la tela con descuento» es el bolsillo; «% sobre la persiana» y '
             '«% sobre el motor» son recargos; por unidad, ml o m² son adicionales (cantidad × Valor '
             '− % de la opción).')
    field_ids = fields.Many2many(
        'safra.field', 'safra_precio_variable_field_rel', 'variable_id', 'field_id',
        string='Campos del cotizador',
        help='Campos del formulario que eligen la opción de esta variable (p. ej. «Perfil» '
             'y «Perfil Sheer»). «Traer variables» crea una línea por opción en los sistemas '
             'que tienen el campo. Vacío: la variable es del sistema (p. ej. recargo por tubo).')
    regla = fields.Text(
        string='Nota (cómo se cobra)',
        help='Solo informativa: describe cómo cobra la plantilla de Safra. No cambia el precio; '
             'el precio sale de la forma de cobro y del valor de cada línea en la pestaña '
             'Variables del sistema.')
    valor_defecto = FloatVacio(
        string='Valor de ejemplo', digits=(12, 2),
        help='Valor que toma «Traer variables» en las opciones que no son «Sin …» cuando no '
             'hay un valor por opción.')
    formula_cantidad = fields.Text(
        string='Cantidad (fórmula)',
        help='Cuánto se cobra de la variable, si no es lo que dice «Se cobra» (1 por unidad, el '
             'ancho por ml de ancho, ancho × alto por m²). Ejemplo, escuadras: '
             '2 if ancho <= 1.5 else redondear_mas(ancho / 0.65). La opción puede tener su propia fórmula en la pestaña '
             'Variables del sistema. Las variables que puede usar están en «Cómo escribir las '
             'fórmulas» (botón de esta lista y de Variables por sistema).')
    # 20-nov (Safra): agrupar las opciones de Referencias por su etiqueta
    # (p. ej. todos los perfiles «Perfil Cuadrado») o configurarlas por ítem.
    # Ayuda a los comerciales.
    mostrar_descuento = fields.Boolean(
        string='Mostrar % de descuento en el portal',
        help='Junto al precio del campo, el portal muestra el % de descuento que lleva (además del precio de '
             'lista tachado), cuando tiene descuento.')
    agrupar = fields.Selection(
        [('item', 'Por ítem'), ('etiqueta', 'Por etiqueta')], string='Precio por', default='item',
        required=True,
        help='Solo en los campos de Referencias (perfiles, motores, cenefas…). Por ítem: una fila '
             'en Variables por sistema por cada línea de la referencia (Cuadrado Blanco, Cuadrado '
             'Cafe…). Por etiqueta: una sola fila por cada Etiqueta de las líneas (p. ej. «Perfil '
             'Cuadrado», código eti:Perfil Cuadrado) que cobra cualquier línea con esa etiqueta; '
             'las líneas sin etiqueta siguen por ítem. Al pasar a Por etiqueta se crean esas filas '
             'en las vigencias que tienen la variable, con el precio de sus líneas si todas tenían '
             'el mismo. Si hay fila por etiqueta y por ítem para la misma línea, cobra la del tipo '
             'elegido aquí.')
    active = fields.Boolean(default=True)
    linea_ids = fields.One2many('safra.precio.variable.linea', 'variable_id', string='Precios por sistema')
    forma_cobro_ayuda = fields.Html(string='Qué significa', compute='_compute_forma_cobro_ayuda',
                                    sanitize=False)
    formas_cobro_tabla = fields.Html(string='Formas de cobro', compute='_compute_forma_cobro_ayuda',
                                     sanitize=False)

    @api.depends('forma_cobro')
    def _compute_forma_cobro_ayuda(self):
        nombres = dict(FORMAS_COBRO)
        filas = Markup('').join(
            Markup('<tr><td class="fw-bold text-nowrap">%s</td><td>%s</td><td class="text-muted">%s</td></tr>')
            % (nombres[code], *FORMAS_COBRO_AYUDA[code]) for code, _n in FORMAS_COBRO)
        tabla = Markup('<table class="table table-sm mb-0"><thead><tr><th>Se cobra</th><th>Qué cobra</th>'
                       '<th>Ejemplo</th></tr></thead><tbody>%s</tbody></table>') % filas
        for rec in self:
            texto, ejemplo = FORMAS_COBRO_AYUDA.get(rec.forma_cobro, ('', ''))
            rec.forma_cobro_ayuda = texto and Markup('<span>%s</span> <span class="text-muted">Ej.: %s</span>') % (
                texto, ejemplo)
            rec.formas_cobro_tabla = tabla

    @api.constrains('formula_cantidad')
    def _check_formula_cantidad(self):
        for rec in self:
            revisar_formula_precio(rec.env, rec.formula_cantidad, 'la cantidad de %s' % rec.name)


class SafraPrecioVariableEtiqueta(models.Model):
    _inherit = 'safra.precio.variable'

    def write(self, vals):
        res = super().write(vals)
        if vals.get('agrupar') == 'etiqueta':
            self._crear_filas_etiqueta()
        if vals.get('forma_cobro') == 'm2_tela':
            self.env['safra.precio.variable.linea'].sudo().search(
                [('variable_id', 'in', self.ids)])._sin_valor_bolsillo()
        return res

    def _crear_filas_etiqueta(self):
        """20-nov (Safra): al pasar la variable a «Por etiqueta», las filas
        por etiqueta en cada sistema y vigencia que ya tienen la variable. Una
        fila nueva toma el Valor, el %, la Condición, la Cantidad y «Aplica» de
        las filas por ítem de esa etiqueta si todas los tienen iguales; si no,
        queda en 0 para ponerle el precio."""
        Linea = self.env['safra.precio.variable.linea'].sudo()
        Color = self.env['safra.fabric.color']
        Preparar = self.env['safra.precio.preparar']
        for variable in self.filtered(lambda v: v.agrupar == 'etiqueta'):
            filas = Linea.search([('variable_id', '=', variable.id)])
            for system in filas.system_id:
                for desde, hasta in sorted({(l.fecha_desde, l.fecha_hasta or False) for l in filas
                                            if l.system_id == system}, key=lambda r: r[0]):
                    Preparar._preparar(system, desde, copiar=False, telas=False, solo_variables=variable,
                                       hasta=hasta)
            # Las filas para todos los sistemas (sin sistema) tienen las suyas,
            # después de las de cada sistema (si no, el sistema no crearía las
            # suyas y seguiría cobrando por ítem).
            self._crear_filas_etiqueta_generales(filas.filtered(lambda l: not l.system_id))
            nuevas = Linea.search([('variable_id', '=', variable.id), ('id', 'not in', filas.ids),
                                   ('opcion_valor', '=like', ETIQUETA + '%')])
            for fila in nuevas:
                etiqueta = normalizar(fila.opcion_valor[len(ETIQUETA):])
                items = filas.filtered(lambda l: (
                    l.system_id == fila.system_id and l.fecha_desde == fila.fecha_desde
                    and l.field_id == fila.field_id and not (l.opcion_valor or '').startswith(ETIQUETA)
                    and any(normalizar(c.etiqueta) == etiqueta for c in Color._lineas_desde_valor(
                        l.opcion_valor, l.field_id, l.system_id))))
                datos = {(l.valor, l.descuento, (l.condicion or '').strip(), (l.formula_cantidad or '').strip(),
                          l.aplica) for l in items}
                if len(datos) == 1:
                    valor, descuento, condicion, cantidad, aplica = datos.pop()
                    fila.write({'valor': valor, 'descuento': descuento, 'condicion': condicion or False,
                                'formula_cantidad': cantidad or False, 'aplica': aplica})

    def _crear_filas_etiqueta_generales(self, filas):
        """Una fila sin sistema por cada etiqueta de las líneas de Referencias
        que cobran las filas por ítem sin sistema (por vigencia y campo)."""
        Linea = self.env['safra.precio.variable.linea'].sudo()
        Color = self.env['safra.fabric.color']
        existentes = {(l.fecha_desde, l.field_id.id, normalizar(l.opcion_valor)) for l in filas}
        nuevas = []
        for fila in filas.sorted(lambda l: (l.vigencia_orden, l.sequence, l.id)):
            valor = (fila.opcion_valor or '').strip()
            if (fila.field_id.field_type != 'ref_categoria' or not valor or valor.startswith(ETIQUETA)
                    or es_opcion_sin(valor, fila.opcion)):
                continue
            for linea in Color._lineas_desde_valor(valor, fila.field_id)[:1]:
                eti = (linea.etiqueta or '').strip()
                clave = (fila.fecha_desde, fila.field_id.id, normalizar(ETIQUETA + eti))
                if eti and clave not in existentes:
                    existentes.add(clave)
                    nuevas.append({'variable_id': fila.variable_id.id, 'field_id': fila.field_id.id,
                                   'opcion_valor': ETIQUETA + eti, 'opcion': eti, 'valor': 0.0,
                                   'fecha_desde': fila.fecha_desde, 'fecha_hasta': fila.fecha_hasta,
                                   'sequence': fila.sequence})
        Linea.create(nuevas)


class SafraPrecioVariableLinea(models.Model):
    _name = 'safra.precio.variable.linea'
    _inherit = ['safra.vigencia.mixin', 'mail.thread', 'safra.historial.importacion']
    _description = 'Precio de una variable en un sistema'
    _order = 'system_id, vigencia_orden desc, variable_sequence, variable_id, sequence, id'

    sequence = fields.Integer(default=10)
    # 20-nov (Safra): sin sistema, la fila aplica a todos los sistemas; la
    # del sistema con la misma opción tiene prioridad (ver _vigentes).
    system_id = fields.Many2one(
        'safra.system', string='Sistema', ondelete='cascade', index=True,
        help='Vacío: la fila aplica a todos los sistemas que tienen el campo. Si un sistema '
             'tiene su propia fila de la misma variable, campo y código de opción, cobra la del '
             'sistema (también si la tiene con «Aplica» apagado: así un sistema no la cobra).')
    variable_id = fields.Many2one('safra.precio.variable', string='Variable', required=True,
                                  ondelete='cascade', index=True)
    variable_sequence = fields.Integer(related='variable_id.sequence', store=True)
    forma_cobro = fields.Selection(related='variable_id.forma_cobro', string='Se cobra')
    forma_cobro_ayuda = fields.Html(related='variable_id.forma_cobro_ayuda')
    variable_code = fields.Char(related='variable_id.code', string='Código de la variable')
    field_id = fields.Many2one(
        'safra.field', string='Campo', ondelete='set null',
        help='Campo del cotizador del que sale la opción.')
    opcion_valor = fields.Char(
        string='Código de la opción',
        help='Lo que guarda el cotizador al elegir la opción (código del artículo en los '
             'campos de Referencias, valor de la lista en los demás, 1 en las casillas). En '
             'pantalla se llena al elegir la «Opción del portal»; al importar el archivo se escribe '
             'aquí. Vacío: la variable aplica sin depender de un campo. En Unificación Mando es '
             'siempre * («Por salto de tubo»: cualquier tubo elegido; la cantidad la dan los '
             'saltos × ancho) y no se puede cambiar.')
    # 17-nov: los campos cuyo código es fijo (Unificación Mando: *) lo
    # muestran de solo lectura.
    opcion_fija = fields.Boolean(compute='_compute_opcion_fija')
    opcion = fields.Char(string='Opción')
    valor = FloatVacio(
        string='Valor', digits=(12, 2), aggregator=False, tracking=True,
        help='Precio por la forma de cobro de la variable; en las de % es el porcentaje '
             '(15 = 15 %). No se usa en «Por m² al precio de la tela con descuento» (bolsillo): '
             'se cobra al precio de la tela escogida.')
    aplica = fields.Boolean(string='Aplica', default=True, tracking=True,
                            help='Si no aplica en el sistema, queda en 0.')
    nota = fields.Char(string='Nota',
                       help='Solo informativa: lo que dice la plantilla de Safra de esta opción.')
    condicion = fields.Text(
        string='Condición',
        help='Cuándo se cobra la opción, como las condiciones de Validaciones. Ejemplo, recargo '
             'por tubo manual: not con_motor and ancho > 3. Vacía: se cobra siempre que se '
             'elija la opción. Las variables que puede usar están en «Cómo escribir las fórmulas».')
    formula_cantidad = fields.Text(
        string='Cantidad (fórmula)',
        help='Cuánto se cobra de esta opción. Vacía: la fórmula de la variable en el Catálogo '
             'de variables o, si tampoco tiene, lo que dice «Se cobra» (1 por unidad, el ancho por '
             'ml de ancho, ancho × alto por m²). Ejemplo, Cover Light de 2 laterales: 2 * alto. '
             'Las variables que puede usar están en «Cómo escribir las fórmulas».')
    descuento = FloatVacio(
        string='% descuento', digits=(5, 2), aggregator=False, tracking=True,
        help='Descuento de la lista base de la opción sobre su valor (15 = 15 %), p. ej. el de '
             'cada modelo de motor o el del estampado. Si la opción tiene un descuento del mes, del '
             'cliente o de fin de colección (Precios › Descuentos, «Aplica a: Accesorio»), se '
             'aplica el mayor, sin sumarlos. No se usa en el bolsillo: lleva el descuento de la tela.')
    # Reunión 13-nov: en exhibición cada motor tiene su tope adicional (p. ej.
    # 17 % del modelo + hasta 10 % más = 27 %).
    # Reunión 20-nov (ajuste 4): lo que baja el motor sin control va por
    # opción del motor y sistema (p. ej. solo el Wifi del Enrollable), como
    # % de descuento o como valor.
    sin_control_tipo = fields.Selection(
        [('pct', '% de descuento'), ('valor', 'Valor')], string='Sin control', default='pct',
        tracking=True,
        help='Motores: cómo baja el motor cuando en Control se elige una opción marcada «Descuento motor '
             'sin control» en Referencias (p. ej. «No Requiero Control»). % de descuento: se suma '
             'a los demás descuentos del motor. Valor: se resta del precio del motor (antes de sus '
             'descuentos), p. ej. el control que trae incluido.')
    descuento_sin_control = FloatVacio(
        string='Valor sin control', digits=(12, 2), aggregator=False, tracking=True,
        help='El % o el valor que dice «Sin control» (5 = 5 % o $ 5). Vacío: el % de Ajustes › '
             'Cotizador Safra, que vale para todos los motores; para que solo unos motores lo tengan, '
             'deje Ajustes en 0 y escríbalo aquí.')
    exhibicion_max = FloatVacio(
        string='Máx. adicional en exhibición (%)', digits=(5, 2), aggregator=False, tracking=True,
        help='Motores: lo que el asesor puede sumar al descuento del motor en una persiana de '
             'exhibición. Vacío: el tope general de Ajustes › Cotizador Safra.')

    @api.model
    def _valores_iniciales(self, system, variable, opcion):
        """Fórmulas y condiciones con que nace una opción al preparar la
        vigencia (cálculo del sprint 2). No pone precios."""
        return {}

    @api.constrains('condicion', 'formula_cantidad')
    def _check_formulas(self):
        for rec in self:
            nombre = '%s «%s» de %s' % (rec.variable_id.name, rec.opcion or '', rec._nombre_sistema())
            revisar_formula_precio(rec.env, rec.condicion, 'la condición de %s' % nombre)
            revisar_formula_precio(rec.env, rec.formula_cantidad, 'la cantidad de %s' % nombre)

    @api.depends('field_id')
    def _compute_opcion_fija(self):
        for rec in self:
            rec.opcion_fija = rec.field_id.code in CAMPOS_CUALQUIER_VALOR

    @api.onchange('field_id')
    def _onchange_opcion_fija(self):
        if self.field_id.code in CAMPOS_CUALQUIER_VALOR:
            self.opcion_valor = CUALQUIER_VALOR
            self.opcion = CAMPOS_CUALQUIER_VALOR[self.field_id.code]

    @api.constrains('field_id', 'opcion_valor', 'aplica')
    def _check_opcion_fija(self):
        for rec in self.filtered(lambda l: l.aplica and l.field_id.code in CAMPOS_CUALQUIER_VALOR):
            if (rec.opcion_valor or '').strip() != CUALQUIER_VALOR:
                raise ValidationError(
                    'En %s el código de la opción es %s («%s»): se cobra con cualquier opción elegida '
                    '(%s · %s).' % (rec.field_id.name, CUALQUIER_VALOR, CAMPOS_CUALQUIER_VALOR[rec.field_id.code],
                                    rec._nombre_sistema(), rec.vigencia))

    @api.constrains('descuento', 'exhibicion_max', 'descuento_sin_control', 'sin_control_tipo')
    def _check_descuento(self):
        for rec in self:
            if (rec.descuento_sin_control or 0) < 0 or (rec.sin_control_tipo != 'valor' and (rec.descuento_sin_control or 0) > 100):
                raise ValidationError('El valor sin control de %s debe ser un %% entre 0 y 100 o un valor '
                                      'mayor o igual a 0 (%s).' % (rec.opcion or rec.variable_id.name, rec.descuento_sin_control))
            if not 0 <= (rec.descuento or 0) <= 100:
                raise ValidationError('El %% de descuento debe estar entre 0 y 100 (%s).' % rec.descuento)
            if not 0 <= (rec.exhibicion_max or 0) <= 100:
                raise ValidationError('El máximo adicional en exhibición debe estar entre 0 y 100 (%s).'
                                      % rec.exhibicion_max)

    @api.constrains('system_id', 'variable_id', 'field_id', 'opcion_valor', 'opcion', 'fecha_desde')
    def _check_unico(self):
        for rec in self:
            if self.search_count([
                    ('id', '!=', rec.id), ('system_id', '=', rec.system_id.id),
                    ('variable_id', '=', rec.variable_id.id), ('field_id', '=', rec.field_id.id),
                    ('opcion_valor', '=', rec.opcion_valor or False),
                    ('opcion', '=', rec.opcion or False), ('fecha_desde', '=', rec.fecha_desde)]):
                raise ValidationError('La variable %s ya tiene la opción «%s» en %s para la vigencia %s.' % (
                    rec.variable_id.name, rec.opcion or rec.opcion_valor or '', rec._nombre_sistema(),
                    rec.vigencia_nombre or rec.vigencia))

    def _nombre_sistema(self):
        self.ensure_one()
        return self.system_id.name or 'todos los sistemas'

    def _clave_opcion(self):
        """Lo que hace que una fila del sistema reemplace a una sin sistema:
        la misma variable, el mismo campo y el mismo código de opción."""
        self.ensure_one()
        return (self.variable_id.id, self.field_id.id, (self.opcion_valor or '').strip())

    # El bolsillo («Por m² al precio de la tela con descuento») se cobra al
    # precio de la tela escogida: Valor y % descuento no se usan y quedan en 0
    # y vacío, también al importar o al copiar una vigencia.
    @api.model_create_multi
    def create(self, vals_list):
        return super().create(vals_list)._sin_valor_bolsillo()

    def write(self, vals):
        res = super().write(vals)
        if {'valor', 'descuento', 'variable_id'} & set(vals):
            self._sin_valor_bolsillo()
        return res

    def _sin_valor_bolsillo(self):
        filas = self.filtered(lambda l: l.forma_cobro == 'm2_tela' and (l.valor or l.descuento))
        if filas:
            filas.write({'valor': 0, 'descuento': False})
        return self

    @api.model
    def _bolsillo_sin_valor(self):
        """Una vez por base: las filas de bolsillo que ya tenían Valor o %."""
        self.sudo().search([('variable_id.forma_cobro', '=', 'm2_tela')])._sin_valor_bolsillo()


# Campos cuyas opciones el portal arma al vuelo: la Unificación de mando
# ofrece los tubos mayores al calculado («R24», «Tubo 2 1/2»). Su precio va en
# una sola opción que aplica a cualquier valor (se cobra por salto de tubo).
CUALQUIER_VALOR = '*'
# 20-nov (Safra): código de una opción por etiqueta («eti:Perfil Cuadrado»):
# cobra cualquier línea de Referencias con esa etiqueta.
ETIQUETA = 'eti:'
CAMPOS_CUALQUIER_VALOR = {'unificacion_mando': 'Por salto de tubo'}

UNIDADES_COBRO = [
    ('m2', 'm²'),
    ('ml_ancho', 'ml (ancho)'),
    ('ml_alto', 'ml (alto)'),
    ('unidad', 'Unidad'),
]


class SafraSystem(models.Model):
    _inherit = 'safra.system'

    def init(self):
        # Revisión 17-nov: se quitó «Grupos SAP» (la carga ya no depende de
        # SAP). En las bases que lo tuvieron, la vista guardada aún lo nombra
        # y no deja validar el formulario del sistema antes de recargarla.
        self.env.cr.execute("""
            UPDATE ir_ui_view
               SET arch_db = replace(arch_db::text, '<field name=\\"sap_grupo\\" placeholder=\\"903\\"/>', '')::jsonb
             WHERE model = 'safra.system' AND arch_db::text LIKE '%sap_grupo%'
        """)

    # Hoja «Consulta - Sistemas» de la plantilla (columnas D y E).
    unidad_cobro = fields.Selection(
        UNIDADES_COBRO, string='Unidad de cobro', default='m2',
        help='Cómo se cobra el sistema: por m² (ancho × alto), por ml del ancho o del alto, '
             'o por unidad.')
    cobro_minimo_tipo = fields.Selection(
        [('area', 'Por área (m²)'), ('alto', 'Por alto (m)'), ('largo', 'Por largo (ml)')],
        string='Cobro mínimo por',
        help='Por área: se cobra al menos ese número de m². Por alto (cortinas, Hanas): el '
             'alto se lleva al mínimo antes de multiplicar. Por largo: en los sistemas por ml.')
    cobro_minimo = FloatVacio(string='Cobro mínimo', digits=(8, 2),
                                help='0 o vacío: sin cobro mínimo.')
    cobro_ancho_min = FloatVacio(
        string='Ancho mínimo cobrado (m)', digits=(8, 2),
        help='Plantilla, «Consulta - Sistemas»: cuando el mínimo es en m² también se cobra al '
             'menos 1 m de ancho y 1 m de alto. Vacío o 0: sin mínimo.')
    cobro_alto_min = FloatVacio(string='Alto mínimo cobrado (m)', digits=(8, 2))
    cobro_subsistemas = IntegerVacio(
        string='Áreas que se cobran', default=1,
        help='2 en los sistemas 2 en 1: se suma el área de los dos subsistemas (cada una con su '
             'tela, según «Con varias telas se cobra»).')
    # Reunión 13-nov: Sheer 2 en 1 y Enrollable 2 en 1 cobran cada tela con su
    # precio (y su descuento); Panel japonés, verticales… la tela más cara.
    cobro_telas = fields.Selection(
        [('mayor', 'La tela más cara por toda el área'),
         ('suma', 'Cada tela con su precio (2 en 1)')],
        string='Con varias telas se cobra', default='mayor', required=True,
        help='La tela más cara: el área se cobra al precio de la tela de mayor precio (Panel '
             'japonés, verticales). Cada tela con su precio: cada subsistema se cobra con su tela '
             'y su descuento, y el de una combinación 2 en 1 va sobre las dos (Sheer 2 en 1, '
             'Enrollable 2 en 1).')
    # Hallazgos R-064 y R-068 (Safra): Abrazadera, Cuadro Lienzo… no se
    # cobran por la tela: no tienen lista base y cobran solo sus variables.
    cobro_sin_tela = fields.Boolean(
        string='Sin precio de tela',
        help='El sistema no se cobra por la Lista de precio base de la tela (p. ej. Abrazadera o Cuadro '
             'Lienzo): la persiana cobra solo sus variables (la abrazadera, las dimensiones, el bastidor…).')
    # Safra (1-dic): en los 2 en 1, la tela que no tiene precio en este
    # sistema se busca en el sistema de su subsistema (Enrollable 2 en 1:
    # Enrollable y Enrollable Premium; Sheer 2 en 1: Enrollable y Sheer
    # Elegance), y lo mismo su descuento.
    sistema_tela1_id = fields.Many2one(
        'safra.system', string='Tela 1 sin precio: buscar en', ondelete='set null',
        help='2 en 1: si la Referencia (tela 1) no tiene precio en la lista de este sistema, se cobra con '
             'el de este sistema. Lo mismo el descuento: si la tela no tiene descuento aquí, se toma el '
             'de este sistema.')
    sistema_tela2_id = fields.Many2one(
        'safra.system', string='Tela 2 sin precio: buscar en', ondelete='set null',
        help='2 en 1: si la Referencia 2 (tela 2) no tiene precio en la lista de este sistema, se cobra '
             'con el de este sistema. Lo mismo el descuento: si la tela no tiene descuento aquí, se toma '
             'el de este sistema.')
    cobro_nota = fields.Char(string='Nota del cobro',
                             help='Lo que dice la plantilla cuando no hay mínimo numérico '
                                  '(«Medidas fijas», «Pendiente»…).')
    precio_base_ids = fields.One2many('safra.precio.base', 'system_id', string='Lista de precio base')
    precio_variable_ids = fields.One2many('safra.precio.variable.linea', 'system_id',
                                          string='Variables de precio')

    def _sistema_de_tela(self, indice):
        """El sistema donde se busca el precio (y el descuento) de la tela
        `indice` (0: Referencia, 1: Referencia 2) cuando este no lo tiene."""
        self.ensure_one()
        sistema = (self.sistema_tela1_id, self.sistema_tela2_id)[indice] if indice in (0, 1) else None
        return sistema if sistema and sistema != self else self.browse()

    @api.model
    def _sistemas_de_telas_2en1(self):
        """Una vez por base: los sistemas de las telas del Enrollable 2 en 1 y
        del Sheer 2 en 1, como los dio Safra."""
        Sistema = self.sudo()

        def uno(nombre):
            return Sistema.search([('name', '=ilike', nombre)], limit=1)

        for nombre, tela1, tela2 in (('ENROLLABLE 2 EN 1', 'ENROLLABLE', 'ENROLLABLE PREMIUM'),
                                     ('SHEER 2 EN 1', 'ENROLLABLE', 'SHEER ELEGANCE')):
            sistema = uno(nombre)
            if sistema and not sistema.sistema_tela1_id and not sistema.sistema_tela2_id:
                sistema.write({'sistema_tela1_id': uno(tela1).id or False,
                               'sistema_tela2_id': uno(tela2).id or False})

    @api.model
    def _sistemas_sin_tela(self):
        """Una vez por base (hallazgos R-064 y R-068): Abrazadera y Cuadro
        Lienzo no se cobran por la tela."""
        self.sudo().search(['|', ('name', '=ilike', 'ABRAZADERA CORTINA'),
                            ('name', '=ilike', 'CUADRO LIENZO')]).write({'cobro_sin_tela': True})

    def _cantidad_cobrada(self, ancho, alto):
        """Cantidad que se cobra según la unidad y el cobro mínimo."""
        self.ensure_one()
        ancho, alto = float(ancho or 0.0), float(alto or 0.0)
        unidad = self.unidad_cobro or 'm2'
        minimo, tipo = self.cobro_minimo or 0.0, self.cobro_minimo_tipo
        if unidad == 'unidad':
            return 1.0
        if unidad in ('ml_ancho', 'ml_alto'):
            largo = ancho if unidad == 'ml_ancho' else alto
            return round(max(largo, minimo) if tipo == 'largo' else largo, 4)
        ancho = max(ancho, self.cobro_ancho_min or 0.0)
        alto = max(alto, self.cobro_alto_min or 0.0)
        if tipo == 'alto':
            alto = max(alto, minimo)
        area = ancho * alto
        if tipo == 'area':
            area = max(area, minimo)
        return round(area * max(self.cobro_subsistemas or 1, 1), 4)

    def _tramos_telas(self, cantidad, filas):
        """[(fila de precio, cantidad)] que se cobran: con «Cada tela con su
        precio», la cantidad se reparte entre los subsistemas y cada uno va
        con su tela (si hay menos telas, la última sigue); si no, toda la
        cantidad a la tela más cara."""
        self.ensure_one()
        if self.cobro_telas != 'suma' or len(filas) < 2:
            return [(max(filas, key=lambda f: f.precio), cantidad)]
        partes = max(self.cobro_subsistemas or 1, len(filas), 1)
        return [(filas[min(i, len(filas) - 1)], cantidad / partes) for i in range(partes)]

    # ------------------------------------------------------------------
    # Telas y variables que aplican al sistema
    # ------------------------------------------------------------------

    def _telas_precio(self):
        """Telas que el portal ofrece en el sistema (Referencias / Telas)."""
        self.ensure_one()
        return self.env['safra.fabric'].sudo().search(
            [('system_ids', 'in', self.id)], order='name').filtered('es_tela')

    def _opciones_precio(self, field):
        """[(valor, etiqueta)] de un campo en este sistema, como las ofrece el
        portal: las líneas de las referencias de su categoría, las opciones
        del sistema o del catálogo, o «Sí» en las casillas."""
        self.ensure_one()
        if field.field_type == 'boolean':
            return [('1', 'Sí')]
        if field.code in CAMPOS_CUALQUIER_VALOR:
            return [(CUALQUIER_VALOR, CAMPOS_CUALQUIER_VALOR[field.code])]
        if field.field_type == 'ref_categoria' and field.ref_category_id:
            # Los mismos valores que guarda el portal: el código de la línea,
            # «ref-<id>» en los controles, los rieles y los códigos repetidos,
            # «0» en «Sin control».
            opciones = self.env['safra.validation.rule.prompt']._opciones_referencia(
                field.ref_category_id, self)
            if opciones:
                return opciones
        mapping = self.mapping_ids.filtered(lambda m: m.field_id == field)[:1]
        opciones = self.env['safra.system.field.option'].sudo().search(
            [('system_field_id', '=', mapping.id)]) if mapping else []
        if opciones:
            return [(o.value, o.name) for o in opciones]
        if field.option_ids:
            return [(o.value, o.name) for o in field.option_ids.sorted('sequence')]
        return [('', field.name or field.code)]

    def _opciones_precio_variable(self, variable, field):
        """Las opciones del campo para la variable: las del portal y, si la
        variable va «Por etiqueta», una por cada Etiqueta de las líneas de
        Referencias (código eti:<etiqueta>). Las líneas sin etiqueta y las
        «Sin …» quedan por ítem."""
        self.ensure_one()
        opciones = self._opciones_precio(field)
        if variable.agrupar != 'etiqueta' or field.field_type != 'ref_categoria' or not field.ref_category_id:
            return opciones
        lineas = {v: linea for v, _e, linea in (
            self.env['safra.validation.rule.prompt']._opciones_referencia(
                field.ref_category_id, self, con_linea=True) or [])}
        res, vistos = [], set()
        for valor, etiqueta in opciones:
            linea = lineas.get(valor)
            eti = (linea.etiqueta or '').strip() if linea else ''
            if eti and not es_opcion_sin(valor, etiqueta):
                valor, etiqueta = ETIQUETA + eti, eti
            if valor not in vistos:
                vistos.add(valor)
                res.append((valor, etiqueta))
        return res

    def _variables_precio(self):
        """[(variable, campo)] del catálogo que aplican al sistema: las que
        tienen uno de sus campos activo en el sistema."""
        self.ensure_one()
        campos = self.mapping_ids.filtered('active').mapped('field_id')
        res = []
        for variable in self.env['safra.precio.variable'].sudo().search([]):
            for field in variable.field_ids & campos:
                res.append((variable, field))
        return res

    def action_preparar_precios(self):
        return {
            'type': 'ir.actions.act_window',
            'name': 'Preparar vigencia de precios',
            'res_model': 'safra.precio.preparar',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_system_ids': [(6, 0, self.ids)]},
        }


class SafraPrecioPreparar(models.TransientModel):
    _name = 'safra.precio.preparar'
    _description = 'Preparar la vigencia de precios de los sistemas'

    system_ids = fields.Many2many('safra.system', string='Sistemas', required=True)
    # La vigencia nueva va por fechas.
    fecha_desde = fields.Date(
        string='Desde', required=True,
        default=lambda self: (self.env['safra.quote']._hoy_colombia() + relativedelta(months=1)).replace(day=1),
        help='Desde qué día rigen los precios nuevos. Por defecto, el primero del mes siguiente.')
    fecha_hasta = fields.Date(
        string='Hasta', help='Hasta qué día rigen (incluido). Vacío: hasta que haya una vigencia más nueva '
                             '(p. ej. una vigencia de un año: Desde 01/01/2027, Hasta 31/12/2027).')
    # El código mes-año de antes (p. ej. 122026) sigue sirviendo: pone Desde
    # en el primer día de ese mes.
    vigencia = fields.Char(string='Mes de inicio', size=6, compute='_compute_vigencia_wizard',
                           inverse='_inverse_vigencia_wizard')
    vigencia_nombre = fields.Char(string='Vigencia', compute='_compute_vigencia_wizard')
    completar = fields.Boolean(
        string='Completar una vigencia que ya existe',
        help='Si el sistema ya tiene esta vigencia, solo agrega lo que le falta (telas o variables '
             'nuevas, por ejemplo una tela recién asociada) sin cambiar los precios que ya tiene.')
    copiar_anterior = fields.Boolean(
        string='Copiar los precios de la vigencia anterior', default=True,
        help='Cada precio y variable de la vigencia anterior más reciente se copia a esta '
             'con el mismo valor, para cambiar solo lo que sube. También las variables sin '
             'sistema (las que aplican a todos los sistemas).')
    traer_telas = fields.Boolean(
        string='Traer las telas del sistema', default=True,
        help='Crea en 0 el precio de las telas del sistema que aún no lo tienen (todos los '
             'colores).')
    traer_variables = fields.Boolean(
        string='Traer las variables del sistema', default=True,
        help='Crea las opciones de las variables del catálogo que el sistema tiene en el '
             'formulario y aún no tienen precio (con el valor de ejemplo de la variable).')
    # 25-nov (Safra): las variables de la vigencia nueva se crean sin sistema
    # (una fila por opción, para todos los sistemas) y en 0.
    variables_sin_sistema = fields.Boolean(
        string='Variables para todos los sistemas (sin sistema)', default=True,
        help='Las variables de la vigencia nueva se crean una sola vez sin sistema: una fila por '
             'opción de los sistemas elegidos, que aplica a todos, con el valor y el % de '
             'descuento en 0. Las variables propias de un sistema (recargo por tubo, vertical '
             'irregular…) quedan con su sistema, también en 0. Después se puede agregar la fila de '
             'un sistema que cobre distinto: manda sobre la de todos. Desmarcado: una fila por '
             'sistema, copiada de la vigencia anterior.')

    @api.depends('fecha_desde', 'fecha_hasta')
    def _compute_vigencia_wizard(self):
        for rec in self:
            rec.vigencia = codigo_vigencia(rec.fecha_desde) if rec.fecha_desde else False
            rec.vigencia_nombre = nombre_rango(rec.fecha_desde, rec.fecha_hasta)

    def _inverse_vigencia_wizard(self):
        for rec in self:
            desde = desde_codigo(rec.vigencia)
            if not desde:
                raise ValidationError('La vigencia debe ser el código mes-año de 6 dígitos, '
                                      'por ejemplo 122026.')
            rec.fecha_desde = desde

    @api.constrains('fecha_desde', 'fecha_hasta')
    def _check_fechas(self):
        for rec in self:
            if rec.fecha_hasta and rec.fecha_hasta < rec.fecha_desde:
                raise ValidationError('«Hasta» no puede ser antes de «Desde».')

    @api.model
    def _rango(self, vigencia, hasta=None):
        """(Desde, Hasta) de una vigencia dada como fecha o como código
        mes-año (llamadas de antes)."""
        desde = vigencia if isinstance(vigencia, date) else desde_codigo(str(vigencia or ''))
        if not desde:
            raise ValidationError('La vigencia «%s» no es válida.' % (vigencia or ''))
        return desde, fields.Date.to_date(hasta) if hasta else False

    def _sistemas_con_vigencia(self):
        """[(sistema, precios, variables)] de los sistemas que ya tienen la vigencia."""
        Base = self.env['safra.precio.base'].sudo().with_context(active_test=False)
        Linea = self.env['safra.precio.variable.linea'].sudo()
        res = []
        for system in self.system_ids:
            dominio = [('system_id', '=', system.id), ('fecha_desde', '=', self.fecha_desde)]
            precios, variables = Base.search_count(dominio), Linea.search_count(dominio)
            if precios or variables:
                res.append((system, precios, variables))
        return res

    def action_preparar(self):
        self.ensure_one()
        existentes = self._sistemas_con_vigencia()
        generales = self.env['safra.precio.variable.linea'].sudo().search_count(
            [('system_id', '=', False), ('fecha_desde', '=', self.fecha_desde)]) \
            if self.variables_sin_sistema and self.traer_variables else 0
        if (existentes or generales) and not self.completar:
            detalle = ['• %s: %d precios de tela y %d variables' % (s.name, p, v) for s, p, v in existentes]
            if generales:
                detalle.append('• Variables para todos los sistemas (sin sistema): %d' % generales)
            raise UserError(
                'La vigencia que empieza el %s ya existe en:\n%s\n\nPara cambiar sus precios, edítelos en las '
                'pestañas Lista de precio base y Variables del sistema, o en Cotizador Safra › Precios. '
                'Para agregarle solo lo que le falta, marque «Completar una vigencia que ya existe».' % (
                    self.fecha_desde.strftime('%d/%m/%Y'), '\n'.join(detalle)))
        desde, hasta = self.fecha_desde, self.fecha_hasta
        if self.variables_sin_sistema:
            creados = self._preparar(self.system_ids, desde, self.copiar_anterior,
                                     self.traer_telas, variables=False, copiar_variables=False, hasta=hasta)
            if self.traer_variables:
                creados = (creados[0], creados[1] + self._preparar_generales(
                    self.system_ids, desde, hasta, copiar=self.copiar_anterior))
        else:
            creados = self._preparar(self.system_ids, desde, self.copiar_anterior,
                                     self.traer_telas, self.traer_variables, hasta=hasta)
            if self.copiar_anterior:
                creados = (creados[0], creados[1] + self._copiar_generales(desde, hasta))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {
                'title': 'Vigencia %s' % self.vigencia_nombre,
                'message': 'Precios de tela creados: %d · variables creadas: %d.' % creados,
                'type': 'success', 'sticky': False,
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }

    @api.model
    def _copiar_generales(self, vigencia, hasta=None):
        """20-nov (Safra): las filas sin sistema (aplican a todos) de la
        vigencia anterior más reciente pasan a esta con el mismo valor, si no
        la tienen. Devuelve cuántas se crearon."""
        desde, hasta = self._rango(vigencia, hasta)
        Linea = self.env['safra.precio.variable.linea'].sudo()
        orden = dia_vigencia(desde)
        anterior = Linea.search([('system_id', '=', False), ('vigencia_orden', '<', orden)],
                                order='vigencia_orden desc', limit=1).vigencia_orden
        if not anterior:
            return 0
        actuales = {(r._clave_opcion(), r.opcion or '') for r in Linea.search(
            [('system_id', '=', False), ('fecha_desde', '=', desde)])}
        n = 0
        for r in Linea.search([('system_id', '=', False), ('vigencia_orden', '=', anterior)]):
            if (r._clave_opcion(), r.opcion or '') not in actuales:
                r.copy({'fecha_desde': desde, 'fecha_hasta': hasta})
                n += 1
        return n

    # Lo que una fila nueva de la vigencia toma de la anterior.
    _CAMPOS_COPIA = ('valor', 'descuento', 'condicion', 'formula_cantidad', 'aplica', 'exhibicion_max',
                     'sin_control_tipo', 'descuento_sin_control', 'nota')

    @api.model
    def _anteriores_generales(self, desde):
        """{clave de la opción: fila} de la que se copian los valores a la
        vigencia nueva sin sistema: la fila sin sistema más reciente antes de
        `desde`; si la opción solo tenía filas por sistema (en la vigencia más
        reciente de cada sistema), la del valor que más se repite entre ellos."""
        Linea = self.env['safra.precio.variable.linea'].sudo()
        orden = dia_vigencia(desde)
        res = {}
        for r in Linea.search([('system_id', '=', False), ('vigencia_orden', '<', orden)],
                              order='vigencia_orden desc, id'):
            res.setdefault(r._clave_opcion(), r)
        por_sistema, ultima = {}, {}
        for r in Linea.search([('system_id', '!=', False), ('vigencia_orden', '<', orden)],
                              order='vigencia_orden desc, id'):
            ultima.setdefault(r.system_id.id, r.vigencia_orden)
            if r.vigencia_orden == ultima[r.system_id.id]:
                por_sistema.setdefault(r._clave_opcion(), []).append(r)
        for clave, filas in por_sistema.items():
            if clave not in res:
                valor = Counter(f.valor for f in filas).most_common(1)[0][0]
                res[clave] = next(f for f in filas if f.valor == valor)
        return res

    @api.model
    def _preparar_generales(self, systems, vigencia, hasta=None, copiar=True):
        """25-nov (Safra): las variables de la vigencia sin sistema: una fila
        por opción de los sistemas (variable, campo y código, como al
        preparar cada sistema); las variables propias de un sistema
        (VARIABLES_SISTEMA) se crean con su sistema. 26-nov (reunión del
        25-nov): con «Copiar los precios», cada fila toma los valores de la
        vigencia anterior (la sin sistema o, si no había, el valor más común
        entre los sistemas) y solo lo nuevo queda en 0, para reconocerlo; sin
        copiar, todo en 0. Solo agrega lo que falta. Devuelve cuántas creó."""
        desde, hasta = self._rango(vigencia, hasta)
        Linea = self.env['safra.precio.variable.linea'].sudo()
        anteriores = self._anteriores_generales(desde) if copiar else {}

        def copia(fila):
            if not fila:
                return {'valor': 0.0, 'descuento': 0.0}
            return {f: fila[f] for f in self._CAMPOS_COPIA}
        claves = {(r.variable_id.id, r.field_id.id, r.opcion_valor or '', r.opcion or '')
                  for r in Linea.search([('system_id', '=', False), ('fecha_desde', '=', desde)])}
        codigos = {clave[:3] for clave in claves}
        sin_sistema = self.env['safra.system']
        n, seq = 0, 10
        for system in systems:
            for variable, field in system._variables_precio():
                opciones = system._opciones_precio_variable(variable, field)
                veces = Counter(valor_op or '' for valor_op, _etiqueta in opciones)
                for valor_op, etiqueta in opciones:
                    seq += 1
                    clave = (variable.id, field.id, valor_op or '', etiqueta or '')
                    # El mismo código en otro sistema (u otra etiqueta) ya está.
                    if clave in claves or (veces[valor_op or ''] == 1 and clave[:3] in codigos):
                        continue
                    previa = anteriores.get((variable.id, field.id, (valor_op or '').strip()))
                    Linea.create(dict(Linea._valores_iniciales(sin_sistema, variable, etiqueta), **copia(previa), **{
                        'system_id': False, 'variable_id': variable.id, 'field_id': field.id,
                        'opcion_valor': valor_op or False, 'opcion': etiqueta or False,
                        'fecha_desde': desde, 'fecha_hasta': hasta, 'sequence': seq,
                    }))
                    claves.add(clave)
                    codigos.add(clave[:3])
                    n += 1
        Variable = self.env['safra.precio.variable'].sudo()
        orden = dia_vigencia(desde)
        # Hallazgo R-051 (Safra): las variables sin campo (recargo por tubo,
        # motor ensamblado…) también van sin sistema, sin duplicar. Las que
        # en la vigencia anterior ya estaban sin sistema se copian así; las
        # que Safra dejó con su sistema siguen con él; las nuevas nacen sin
        # sistema y en 0.
        generales_var = set()
        nuevas_sin_sistema = {(r.variable_id.id, r.opcion or '') for r in Linea.search(
            [('system_id', '=', False), ('field_id', '=', False), ('fecha_desde', '=', desde)])}
        for code in dict.fromkeys(c for c, *_r in VARIABLES_SISTEMA):
            variable = Variable.search([('code', '=', code)], limit=1)
            if not variable or not any(system.code in cods for c, cods, *_r in VARIABLES_SISTEMA if c == code
                                       for system in systems):
                continue
            previas = Linea.search([('variable_id', '=', variable.id), ('field_id', '=', False),
                                    ('vigencia_orden', '<', orden)], order='vigencia_orden desc')
            sin_sistema_prev = previas.filtered(lambda r: not r.system_id)
            sin_sistema_prev = sin_sistema_prev.filtered(
                lambda r: r.vigencia_orden == sin_sistema_prev[:1].vigencia_orden)
            if sin_sistema_prev:
                generales_var.add(variable.id)
                for previa in sin_sistema_prev:
                    if (variable.id, previa.opcion or '') in nuevas_sin_sistema:
                        continue
                    Linea.create(dict(copia(previa if copiar else None), **{
                        'system_id': False, 'variable_id': variable.id, 'opcion': previa.opcion or False,
                        'condicion': previa.condicion or False, 'aplica': previa.aplica,
                        'fecha_desde': desde, 'fecha_hasta': hasta, 'sequence': 900,
                    }))
                    nuevas_sin_sistema.add((variable.id, previa.opcion or ''))
                    n += 1
            elif not previas:
                generales_var.add(variable.id)
                for c, _cods, opcion, _valor, aplica, nota in VARIABLES_SISTEMA:
                    if c != code or (variable.id, opcion) in nuevas_sin_sistema:
                        continue
                    Linea.create(dict(Linea._valores_iniciales(sin_sistema, variable, opcion), **copia(None), **{
                        'system_id': False, 'variable_id': variable.id, 'opcion': opcion,
                        'aplica': aplica, 'nota': nota or False,
                        'fecha_desde': desde, 'fecha_hasta': hasta, 'sequence': 900,
                    }))
                    nuevas_sin_sistema.add((variable.id, opcion))
                    n += 1
        for system in systems:
            propias = {(r.variable_id.id, r.opcion or '') for r in Linea.search(
                [('system_id', '=', system.id), ('fecha_desde', '=', desde)])}
            for code, codigos_sistema, opcion, _valor, aplica, nota in VARIABLES_SISTEMA:
                variable = Variable.search([('code', '=', code)], limit=1)
                if system.code not in codigos_sistema or not variable or (variable.id, opcion) in propias \
                        or variable.id in generales_var:
                    continue
                previa = Linea.search([('system_id', '=', system.id), ('variable_id', '=', variable.id),
                                       ('opcion', '=', opcion), ('vigencia_orden', '<', orden)],
                                      order='vigencia_orden desc', limit=1) if copiar else Linea
                Linea.create(dict(Linea._valores_iniciales(system, variable, opcion),
                                  **({'aplica': aplica, 'nota': nota or False} if not previa else {}),
                                  **copia(previa), **{
                    'system_id': system.id, 'variable_id': variable.id, 'opcion': opcion,
                    'fecha_desde': desde, 'fecha_hasta': hasta, 'sequence': 900,
                }))
                n += 1
        self.env['safra.precio.opcion']._sincronizar(systems)
        return n

    @api.model
    def _preparar(self, systems, vigencia, copiar=True, telas=True, variables=True,
                  solo_variables=None, copiar_variables=True, hasta=None):
        """Crea las filas de la vigencia en los sistemas: las opciones de las
        variables en 0 (o con el valor de ejemplo de la variable) y las
        variables del sistema. Devuelve (precios de tela creados, variables
        creadas)."""
        desde, hasta = self._rango(vigencia, hasta)
        Base = self.env['safra.precio.base'].sudo()
        Linea = self.env['safra.precio.variable.linea'].sudo()
        orden = dia_vigencia(desde)
        n_base = n_var = 0
        anterior_general = Linea.search([('system_id', '=', False), ('vigencia_orden', '<=', orden)],
                                        order='vigencia_orden desc', limit=1).vigencia_orden
        generales = {linea._clave_opcion() for linea in Linea.search(
            [('system_id', '=', False), ('vigencia_orden', '=', anterior_general)])} if anterior_general else set()
        for system in systems:
            base_vig = Base.search([('system_id', '=', system.id), ('fecha_desde', '=', desde)])
            claves_base = {(r.fabric_id.id, r.color_id.id, r.fabric2_id.id, r.color2_id.id) for r in base_vig}
            var_vig = Linea.search([('system_id', '=', system.id), ('fecha_desde', '=', desde)])
            claves_var = {(r.variable_id.id, r.field_id.id, r.opcion_valor or '', r.opcion or '')
                          for r in var_vig}
            codigos_var = {clave[:3] for clave in claves_var}
            telas_sistema = system._telas_precio()
            if copiar:
                anterior = Base.search([('system_id', '=', system.id), ('vigencia_orden', '<', orden)],
                                       order='vigencia_orden desc', limit=1).vigencia_orden
                for r in Base.search([('system_id', '=', system.id), ('vigencia_orden', '=', anterior)]) \
                        if anterior else []:
                    # Una tela que ya no está asociada al sistema no pasa al mes nuevo.
                    if (r.fabric_id and r.fabric_id not in telas_sistema) or \
                            (r.fabric2_id and r.fabric2_id not in telas_sistema):
                        continue
                    clave = (r.fabric_id.id, r.color_id.id, r.fabric2_id.id, r.color2_id.id)
                    if clave not in claves_base:
                        r.copy({'fecha_desde': desde, 'fecha_hasta': hasta})
                        claves_base.add(clave)
                        n_base += 1
                anterior = Linea.search([('system_id', '=', system.id), ('vigencia_orden', '<', orden)],
                                        order='vigencia_orden desc', limit=1).vigencia_orden \
                    if copiar_variables else False
                for r in Linea.search([('system_id', '=', system.id), ('vigencia_orden', '=', anterior)]) \
                        if anterior else []:
                    clave = (r.variable_id.id, r.field_id.id, r.opcion_valor or '', r.opcion or '')
                    if clave not in claves_var:
                        r.copy({'fecha_desde': desde, 'fecha_hasta': hasta})
                        claves_var.add(clave)
                        codigos_var.add(clave[:3])
                        n_var += 1
            if telas:
                for fabric in telas_sistema:
                    if (fabric.id, False, False, False) not in claves_base:
                        Base.create({'system_id': system.id, 'fabric_id': fabric.id,
                                     'precio': 0, 'fecha_desde': desde, 'fecha_hasta': hasta})
                        claves_base.add((fabric.id, False, False, False))
                        n_base += 1
            if variables:
                seq = 10
                for variable, field in system._variables_precio():
                    if solo_variables is not None and variable not in solo_variables:
                        continue
                    opciones = system._opciones_precio_variable(variable, field)
                    veces = Counter(valor_op or '' for valor_op, _etiqueta in opciones)
                    for valor_op, etiqueta in opciones:
                        seq += 1
                        clave = (variable.id, field.id, valor_op or '', etiqueta or '')
                        if clave in claves_var:
                            continue
                        # 20-nov (Safra): la opción que tiene fila para todos los
                        # sistemas no se crea en el sistema (le ganaría).
                        if (variable.id, field.id, (valor_op or '').strip()) in generales:
                            continue
                        # Un código que el portal ofrece una sola vez ya está si la
                        # vigencia lo tiene, aunque con otro nombre (la etiqueta cambió
                        # o era de una referencia archivada). Si lo ofrece con varias
                        # etiquetas, cada etiqueta es una opción distinta.
                        if veces[valor_op or ''] == 1 and clave[:3] in codigos_var:
                            continue
                        sin = es_opcion_sin(valor_op, etiqueta)
                        valor = 0.0 if sin else variable.valor_defecto
                        Linea.create(dict(Linea._valores_iniciales(system, variable, etiqueta), **{
                            'system_id': system.id, 'variable_id': variable.id, 'field_id': field.id,
                            'opcion_valor': valor_op or False, 'opcion': etiqueta or False,
                            'valor': valor, 'fecha_desde': desde, 'fecha_hasta': hasta, 'sequence': seq,
                        }))
                        claves_var.add(clave)
                        codigos_var.add(clave[:3])
                        n_var += 1
                # Las variables del sistema (sin campo del cotizador: recargo
                # por tubo, vertical irregular…), si la vigencia no las trae.
                Variable = self.env['safra.precio.variable'].sudo()
                for code, codigos, opcion, valor, aplica, nota in VARIABLES_SISTEMA:
                    variable = Variable.search([('code', '=', code)], limit=1)
                    if (system.code not in codigos or not variable
                            or (solo_variables is not None and variable not in solo_variables)
                            or (variable.id, False, '', opcion) in claves_var
                            or (variable.id, False, '') in generales):
                        continue
                    Linea.create(dict(Linea._valores_iniciales(system, variable, opcion), **{
                        'system_id': system.id, 'variable_id': variable.id, 'opcion': opcion,
                        'valor': valor, 'aplica': aplica, 'nota': nota or False,
                        'fecha_desde': desde, 'fecha_hasta': hasta, 'sequence': 900,
                    }))
                    claves_var.add((variable.id, False, '', opcion))
                    n_var += 1
        if variables:
            self.env['safra.precio.opcion']._sincronizar(systems)
        return n_base, n_var


def es_opcion_sin(valor, etiqueta):
    """Las opciones «Sin …», «No» o «0» no llevan precio."""
    texto = normalizar(etiqueta)
    return (str(valor or '').strip().lower() in ('0', 'sin', 'no', 'false')
            or texto.startswith(' sin ') or texto.strip() in ('no', 'ninguno', 'ninguna'))


# ----------------------------------------------------------------------
# Carga inicial (una sola vez por base): plantilla de Safra del 3-nov y
# guía de Laura del 5-nov. Todo queda editable en Cotizador › Precios.
# ----------------------------------------------------------------------
# Hoja «Consulta - Sistemas»: código → (unidad, tipo de mínimo, mínimo,
# áreas que se cobran, nota). En m² también se cobra al menos 1 m de ancho y
# 1 m de alto (nota de la hoja). Cortinas y Hanas: mínimo de alto 2,20 m
# (tarea 13101; pregunta 2 de la guía, pendiente con Safra).
COBRO_SISTEMAS = {
    '01': ('m2', 'area', 1.0, 1, ''),
    '02': ('m2', 'area', 1.2, 1, ''),
    '04': ('m2', False, 0.0, 1, 'Pendiente (sin hoja en la plantilla)'),
    '06': ('m2', 'area', 1.0, 1, ''),
    '08': ('m2', 'area', 1.0, 1, ''),
    '10': ('m2', 'area', 1.0, 1, ''),
    '11': ('m2', 'area', 1.6, 1, ''),
    '15': ('ml_ancho', 'largo', 1.0, 1, ''),
    '16': ('m2', 'area', 1.0, 1, ''),
    '31': ('ml_ancho', 'largo', 3.0, 1, ''),
    '32': ('m2', 'area', 1.0, 2, ''),
    '33': ('unidad', False, 0.0, 1, 'Sin mínimo'),
    '34': ('unidad', False, 0.0, 1, 'Sin mínimo'),
    '39': ('m2', 'area', 1.0, 1, ''),
    '40': ('m2', 'area', 1.6, 1, ''),
    '41': ('m2', 'alto', 2.2, 1, ''),
    '42': ('m2', 'area', 1.0, 1, ''),
    '43': ('m2', False, 0.0, 1, 'Pendiente (sin hoja en la plantilla)'),
    '48': ('m2', 'area', 1.6, 1, ''),
    '49': ('m2', 'alto', 2.2, 1, ''),
    '50': ('ml_alto', 'largo', 3.2, 1, ''),
    '51': ('ml_alto', 'largo', 1.0, 1, ''),
    '53': ('ml_ancho', 'largo', 2.2, 1, ''),
    '54': ('m2', 'area', 1.6, 1, ''),
    '55': ('m2', 'area', 1.6, 1, ''),
    '56': ('unidad', False, 0.0, 1, 'Medidas fijas'),
    '57': ('m2', 'alto', 2.2, 1, ''),
    '58': ('ml_ancho', 'largo', 1.0, 1, ''),
    '60': ('m2', 'area', 1.0, 1, ''),
    '61': ('m2', 'area', 1.0, 2, ''),
    '63': ('m2', 'area', 1.0, 1, ''),
    '64': ('unidad', False, 0.0, 1, 'Sin mínimo'),
    '65': ('ml_ancho', 'largo', 2.0, 1, ''),
}

# Catálogo de variables de la guía (sprint 2.2): código, nombre, tipo, forma
# de cobro, campos del cotizador, valor de ejemplo y nota de cómo se cobra.
# Reunión 13-nov: el módulo no trae precios; los pone Safra (en pantalla o
# exportando e importando la lista), así que el valor de ejemplo es 0.
SOPORTE_DEPENDIENTE_REGLA = ('$30.000 por cada soporte central dependiente que se arma en el configurador de '
                             'secuencia (Mismo cabezal). Cantidad: soportes_dependientes (se cobra en la persiana '
                             'de la izquierda del soporte).')

VARIABLES = [
    ('perfil', 'Perfil inferior', 'recargo', 'm2', ('perfil', 'perfil_sheer', 'perfileria2'), 0,
     'Estándar +0, cuadrado +$2.700/m², lujo +$3.600/m² (Sheer: estándar o deluxe).'),
    ('cover_light', 'Perfil Cover Light', 'adicional', 'ml_alto', ('cover_light_profile',), 0,
     'Laterales: 1 (alto), 2 (2 altos) o 3 (2 altos + ancho) × $22.000/ml.'),
    ('felpa', 'Felpa Cover Light', 'adicional', 'ml_alto', ('coverlight_felpa',), 0,
     '2 laterales × alto × $3.000/ml.'),
    ('motor', 'Motor', 'adicional', 'unidad', ('motor',), 0,
     'Precio del motor × (1 − % de descuento del modelo).'),
    ('accesorio_motor', 'Accesorio del motor', 'adicional', 'unidad', ('control', 'interruptor_rf'), 0,
     'Monocanal $0, multicanal $59.300, interruptor $129.500.'),
    ('cenefa', 'Cenefa (PVC o metálica)', 'adicional', 'ml_ancho', ('cenefa_panel',), 0,
     'PVC clásica $25.000/ml, PVC moderna $30.000/ml, metálica (riel panel) $22.000/ml.'),
    ('cenefa_entera', 'Cenefa tela entera', 'recargo', 'ml_ancho', ('corte_cenefa',), 0,
     'Recargo de $22.000/ml cuando se pide la tela entera (solo referencias básicas).'),
    ('unificacion', 'Unificación de mando', 'adicional', 'ml_ancho', ('unificacion_mando',), 0,
     'Por cada salto de tubo × ancho: R8→R16 o R16→R24 un salto ($10.500/ml); R8→R24 dos '
     '($21.000/ml). Cantidad: saltos_unificacion * ancho.'),
    ('estampado', 'Estampado', 'adicional', 'm2', ('design_print',), 0,
     '$36.200/m² (con el descuento del mes, $32.580/m²).'),
    ('escuadras', 'Escuadras', 'adicional', 'unidad', ('escuadras',), 0,
     'Hasta 1,5 m, 2; de ahí redondear_mas(ancho / 0,65), × precio del tamaño: 7,5 cm $1.100 · 9 cm $3.600 · 10,5 cm $1.320 · '
     '12 cm $3.800 · 15 cm $4.679.'),
    ('bolsillo', 'Bolsillo', 'adicional', 'm2', ('bolsillo_size',), 0,
     '(5, 8 o 10 cm) × 2 × ancho × precio de la tela con descuento.'),
    ('cabezal_forrado', 'Cabezal forrado', 'adicional', 'ml_ancho', ('cabezal_forrado',), 0,
     'Ancho × $11.000/ml.'),
    ('abrazadera', 'Abrazadera (cortinas)', 'adicional', 'unidad', ('abrazadera',), 0,
     '0,8 m $8.750 · 1 m $21.000 · 1,2 m $25.000; cantidad por definir.'),
    ('recargo_tubo', 'Recargo por tubo', 'recargo', 'pct_persiana', (), 0,
     '15 % sobre (persiana con descuento + bolsillo) si el ancho manual pasa de 3 m o el '
     'motorizado pasa de 3,51 m.'),
    ('entretela', 'Entretela blackout (Hanas)', 'recargo', 'pct_persiana', ('tipo_entretela',), 0,
     '15 % sobre la persiana con descuento con entretela blackout.'),
    ('dobladillo', 'Dobladillo (cortinas)', 'recargo', 'pct_persiana', ('bajofalso',), 0,
     'Paños +10 %, bajo falso +5 % sobre la persiana con descuento.'),
    ('profundidad_onda', 'Profundidad de onda 2,8', 'recargo', 'pct_base',
     ('profundidad_onda', 'profundidad_onda_c'), 0,
     'Onda moderna +7 %, pliegue francés +10 % sobre el precio base.'),
    ('vertical_irregular', 'Vertical irregular', 'recargo', 'pct_base', (), 0,
     'Precio de la vertical normal × 1,3.'),
    ('vertical_premium', 'Vertical Premium', 'adicional', 'm2', (), 0,
     'Precio de la tela + $20.000/m².'),
    ('motor_ensamblado', 'Motor ensamblado', 'recargo', 'pct_motor', (), 0,
     'Precio del motor × 1,15.'),
    # Matriz unificada: generan cobro aunque no están en la plantilla de
    # precios (valor y forma de cobro por confirmar con Safra).
    ('sesgo', 'Sesgo', 'adicional', 'ml_ancho',
     ('sesgo', 'sesgo_tela_2', 'sesgo_tela_3', 'sesgo_tela_4', 'sesgo_tela_5'), 0,
     'Matriz, filas 24-44: el sesgo genera un cobro adicional. Valor y forma de cobro por '
     'confirmar con Safra.'),
    ('cargador', 'Cargador del motor', 'adicional', 'unidad', ('requires_charger',), 0,
     'Matriz, fila 58: ¿Requiere Cargador? genera cobro. Valor por confirmar con Safra.'),
    # Hallazgo R-085 (Safra): cada soporte dependiente de la secuencia.
    ('soporte_dependiente', 'Soporte central dependiente', 'adicional', 'unidad', ('same_header',), 0,
     SOPORTE_DEPENDIENTE_REGLA),
]

# Variables del sistema (sin campo del cotizador): (variable, sistemas,
# opción, valor, aplica, nota).
VARIABLES_SISTEMA = [
    ('recargo_tubo', ('01', '06'), 'Manual', 15, True, 'ancho > 3,00 m (mecanismo R24 / tubo 2")'),
    ('recargo_tubo', ('01', '06'), 'Motorizado', 15, True, 'ancho > 3,51 m (tubo 2 1/2")'),
    ('recargo_tubo', ('02',), 'Manual', 15, False, 'Pregunta 7 de la guía: confirmar con Safra'),
    # La lista de SAP trae la vertical irregular con su propio precio (ya con
    # el 30 %): la variable queda sin aplicar para no cobrarlo dos veces.
    ('vertical_irregular', ('55',), 'Sobre la vertical normal', 30, False,
     'La lista de SAP ya trae el precio de la vertical irregular (+30 %). Actívela solo si la '
     'Lista de precio base de este sistema tiene el precio de la vertical normal.'),
    ('vertical_premium', ('48',), 'Sobre el precio de la tela', 20000, True, ''),
    ('motor_ensamblado', ('33', '34'), 'Motor + tubo/riel + soportes', 15, True, ''),
]

class SafraSystemCarga(models.Model):
    _inherit = 'safra.system'

    LISTAS_INSUMOS = ('pricelist_safra_decorador', 'pricelist_safra_publico', 'pricelist_safra_paquete')

    def _quitar_listas_insumos(self, _ids=None):
        """Borra las listas Decorador, Público y Paquete que creaba el 2.1:
        el cálculo del precio no las usa. Solo si están vacías y ningún
        cliente ni pedido las tiene; si no, se dejan."""
        Data = self.env['ir.model.data'].sudo()
        for nombre in self.LISTAS_INSUMOS:
            dato = Data.search([('module', '=', 'website_quotes_safra'), ('name', '=', nombre),
                                ('model', '=', 'product.pricelist')], limit=1)
            lista = self.env['product.pricelist'].sudo().with_context(active_test=False).browse(
                dato.res_id).exists()
            usada = lista and (
                lista.item_ids
                or self.env['res.partner'].sudo().with_context(active_test=False).search_count(
                    [('specific_property_product_pricelist', '=', lista.id)])
                or ('sale.order' in self.env and self.env['sale.order'].sudo().search_count(
                    [('pricelist_id', '=', lista.id)])))
            if usada:
                _logger.info('La lista %s se deja: tiene líneas o está en uso.', lista.name)
                continue
            lista.unlink()
            dato.unlink()

    def _ajuste_soporte_dependiente(self, _ids=None):
        """Hallazgo R-085 (Safra), una sola vez por base: $30.000 por cada
        soporte central dependiente de la secuencia. Crea la variable (campo
        Mismo cabezal) y su fila sin sistema, que cobra en los sistemas que
        tienen ese campo, en la última vigencia de las variables sin
        sistema; si Safra ya la tiene, no la toca."""
        Variable = self.env['safra.precio.variable'].sudo().with_context(active_test=False)
        Linea = self.env['safra.precio.variable.linea'].sudo()
        campo = self.env['safra.field'].sudo().with_context(active_test=False).search(
            [('code', '=', 'same_header')], limit=1)
        variable = Variable.search([('code', '=', 'soporte_dependiente')], limit=1)
        if not variable:
            ultima = Variable.search([], order='sequence desc', limit=1)
            variable = Variable.create({
                'sequence': (ultima.sequence or 0) + 10, 'code': 'soporte_dependiente',
                'name': 'Soporte central dependiente', 'tipo': 'adicional', 'forma_cobro': 'unidad',
                'formula_cantidad': 'soportes_dependientes', 'regla': SOPORTE_DEPENDIENTE_REGLA,
                'field_ids': [(6, 0, campo.ids)],
            })
        if not campo or Linea.search_count([('variable_id', '=', variable.id)]):
            return
        general = Linea.search([('system_id', '=', False)], order='fecha_desde desc', limit=1)
        hoy = self.env['safra.quote']._hoy_colombia()
        Linea.create({
            'system_id': False, 'variable_id': variable.id, 'field_id': campo.id, 'opcion_valor': '1',
            'opcion': 'Sí', 'valor': 30000, 'condicion': 'soportes_dependientes > 0', 'aplica': True,
            'sequence': 900,
            'fecha_desde': general.fecha_desde or hoy.replace(day=1),
            'fecha_hasta': general.fecha_hasta or False,
        })

    def _ajuste_precios_21(self, _ids=None):
        """Sprint 2.1 (tarea 13101), una sola vez por base: cobro de cada
        sistema (hoja «Consulta - Sistemas») y catálogo de variables de la
        guía. Lo que ya exista se conserva. Reunión 13-nov: no crea filas de
        precios ni de variables (Safra sigue parametrizando referencias y
        sistemas); las crea Safra con «Preparar vigencia» y pone los precios
        en pantalla o exportando e importando la lista."""
        Param = self.env['ir.config_parameter'].sudo()
        marca = 'website_quotes_safra.ajuste_precios_21'
        if Param.get_param(marca):
            return
        Param.set_param(marca, '1')
        System = self.sudo().with_context(active_test=False)
        sistemas = {s.code: s for s in System.search([('code', 'in', list(COBRO_SISTEMAS))])}
        for code, (unidad, tipo, minimo, areas, nota) in COBRO_SISTEMAS.items():
            s = sistemas.get(code)
            if not s or s.cobro_minimo_tipo or s.cobro_nota:
                continue
            s.write({
                'unidad_cobro': unidad, 'cobro_minimo_tipo': tipo, 'cobro_minimo': minimo,
                'cobro_subsistemas': areas, 'cobro_nota': nota or False,
                'cobro_ancho_min': 1.0 if unidad == 'm2' and tipo else 0.0,
                'cobro_alto_min': 1.0 if unidad == 'm2' and tipo else 0.0,
            })
        Variable = self.env['safra.precio.variable'].sudo().with_context(active_test=False)
        Field = self.env['safra.field'].sudo().with_context(active_test=False)
        for seq, (code, name, tipo, forma, campos, defecto, regla) in enumerate(VARIABLES, start=1):
            variable = Variable.search([('code', '=', code)], limit=1)
            if not variable:
                variable = Variable.create({
                    'sequence': seq * 10, 'code': code, 'name': name, 'tipo': tipo,
                    'forma_cobro': forma, 'valor_defecto': defecto, 'regla': regla,
                    'field_ids': [(6, 0, Field.search([('code', 'in', list(campos))]).ids)],
                })
