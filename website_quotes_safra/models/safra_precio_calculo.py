# -*- coding: utf-8 -*-
"""Sprint 2 de precios (variables, descuentos y desglose).

Guía de Laura «Safra – Guía de la plantilla de precios para desarrollo
(Sprint 2)» y archivo de Safra «Plantilla_Listas_Precio_031126». Fórmula
general de la plantilla, en este orden:

1. Precio de lista: cantidad cobrada × (precio de la tela más cara + recargo
   del perfil u otros recargos por m², y los % sobre el precio base).
2. Descuento: uno solo (lista del cliente, promoción del mes o lista base;
   con exhibición, el que digita el asesor) sobre el precio de lista.
3. Bolsillo: m² al precio de la tela con descuento.
4. Recargos %: sobre la persiana con descuento (y el bolsillo).
5. Adicionales: cada uno con su cantidad, su valor y su propio descuento
   (motor por modelo, estampado).
6. Safra Express: % sobre el total de la persiana.

Todo lo que cambia el precio está en pantalla (Cotizador › Precios): el
valor de cada opción, su condición, su cantidad y su descuento.
"""
import math
import re
from datetime import date
from collections import Counter
from decimal import ROUND_HALF_UP, Decimal

from dateutil.relativedelta import relativedelta
from markupsafe import Markup, escape

from odoo import api, fields, models
from odoo.fields import Domain
from odoo.exceptions import UserError, ValidationError

from . import safra_reglas_17 as R17
from .safra_panel import evaluar_formula
from .safra_precio import (dia_vigencia, CAMPOS_CUALQUIER_VALOR, CUALQUIER_VALOR, ETIQUETA, FORMAS_BASE, FORMAS_PCT,
                           normalizar)


def redondear(valor, decimales=0):
    """REDONDEAR de Excel (ROUND): el ,5 sube (6,5 → 7)."""
    paso = Decimal(1).scaleb(-int(decimales))
    return float(Decimal(repr(float(valor or 0))).quantize(paso, rounding=ROUND_HALF_UP))


def redondear_mas(valor, decimales=0):
    """REDONDEAR.MAS de Excel (ROUNDUP): siempre hacia arriba (6,15 → 7)."""
    factor = 10 ** int(decimales)
    valor = float(valor or 0)
    return math.copysign(math.ceil(round(abs(valor) * factor, 9)) / factor, valor)


def redondear_menos(valor, decimales=0):
    """REDONDEAR.MENOS de Excel (ROUNDDOWN): siempre hacia abajo (6,85 → 6)."""
    factor = 10 ** int(decimales)
    valor = float(valor or 0)
    return math.copysign(math.floor(round(abs(valor) * factor, 9)) / factor, valor)


def pesos(valor):
    """$ 1.234.568 (pesos colombianos sin decimales)."""
    return '$ %s' % '{:,.0f}'.format(redondear(valor)).replace(',', '.')


def numero(valor, decimales=2):
    texto = ('{:,.%df}' % decimales).format(float(valor or 0))
    return texto.replace(',', '_').replace('.', ',').replace('_', '.')


def porcentaje(valor):
    texto = numero(valor, 2).rstrip('0').rstrip(',')
    return '%s %%' % texto


# Clientes a los que se cotiza: los contactos principales (empresas o
# personas sin empresa), sin los usuarios internos. Es la misma lista en el
# selector de cliente del portal y en «Clientes» de la lista del cliente.
DOMINIO_CLIENTES = [('parent_id', '=', False), ('user_ids', 'not any', [('share', '=', False)])]

EXHIBICION_AYUDA = ('Se suma al descuento que ya tiene la tela; la suma no puede pasar del máximo. '
                    'Requiere la aprobación de Gerencia comercial.')

ORDEN_GRUPOS = ('base', 'descuento', 'tela', 'recargo', 'adicional', 'express')

MODOS_DESCUENTO = [
    ('prioridad', 'Por prioridad, en el orden de Precios › Orden de los descuentos'),
    ('mayor', 'El mayor de todos'),
]

# Matriz, fila 49: los descuentos que compiten por la persiana. Safra los
# ordena en Precios › Orden de los descuentos; este es el orden inicial.
ORDEN_DESCUENTOS = [
    ('cliente', 'Lista del cliente',
     'Un descuento de tipo «Lista del cliente» que tiene a este cliente (o a su empresa).'),
    ('general', 'Lista general del portal',
     'Un descuento de tipo «Lista del cliente» sin clientes: vale para todos los del portal.'),
    ('mes', 'Promoción del mes',
     'Un descuento de tipo «Promoción del mes» vigente en la fecha de la cotización.'),
    ('coleccion', 'Fin de colección',
     'Un descuento de tipo «Fin de colección / hasta agotar existencias» vigente.'),
    ('lista_base', 'Lista de precio base',
     'Una promoción del mes con lista de telas o de accesorios (Precios › Descuentos) o el % descuento '
     'de la opción (motor, estampado…) en Precios › Variables por sistema.'),
]

TIPOS_DESCUENTO = [
    ('cliente', 'Lista del cliente'),
    ('mes', 'Promoción del mes'),
    ('coleccion', 'Fin de colección / hasta agotar existencias'),
]


class SafraPrecioDescuentoOrden(models.Model):
    """Matriz, fila 49: en qué orden se busca el descuento de la persiana
    cuando en Ajustes el modo es «Por prioridad» (se aplica el primero que
    exista). Safra lo cambia arrastrando las filas."""
    _name = 'safra.precio.descuento.orden'
    _description = 'Orden de los descuentos'
    _order = 'sequence, id'
    _rec_name = 'code'

    _code_uniq = models.Constraint('UNIQUE(code)', 'Cada descuento va una sola vez en el orden.')

    sequence = fields.Integer(string='Orden', default=10)
    code = fields.Selection([(c, n) for c, n, _d in ORDEN_DESCUENTOS], string='Descuento',
                            required=True, readonly=True)
    descripcion = fields.Char(string='Cuándo aplica', compute='_compute_descripcion')

    @api.depends('code')
    def _compute_descripcion(self):
        textos = {c: d for c, _n, d in ORDEN_DESCUENTOS}
        for rec in self:
            rec.descripcion = textos.get(rec.code, '')

    @api.model
    def _orden(self):
        """Códigos en el orden de la pantalla; los que falten van al final
        en el orden inicial."""
        orden = self.sudo().search([]).mapped('code')
        return orden + [c for c, _n, _d in ORDEN_DESCUENTOS if c not in orden]


class SafraPrecioDescuento(models.Model):
    """Guía 2.3 y matriz, fila 49: descuentos no acumulables. Lista del
    cliente (permanente, VIP o el general del portal), promoción del mes y
    fin de colección; de la persiana (tela) o de un accesorio. Reunión
    13-nov: nunca se suman, se aplica el mayor; cada carga queda en el
    historial con quién la autorizó."""
    _name = 'safra.precio.descuento'
    # Tarea 13416, punto 1: trazabilidad de los cambios de los descuentos;
    # actividades para el aviso de vencimiento de las listas del cliente.
    _inherit = ['mail.thread', 'mail.activity.mixin', 'safra.historial.importacion']
    _description = 'Descuento de precio (lista del cliente, promoción del mes o fin de colección)'
    _order = 'tipo, fecha_inicio desc, id desc'

    name = fields.Char(string='Nombre', required=True, tracking=True)
    codigo_lista = fields.Char(
        string='Código de la lista', index=True, tracking=True,
        help='Código para reconocer los descuentos de una misma lista (p. ej. 112026). Sirve para '
             'filtrarlos o agruparlos al exportarlos y volverlos a importar.')
    tipo = fields.Selection(
        TIPOS_DESCUENTO, string='Tipo', required=True, default='mes', tracking=True,
        help='Lista del cliente: lo negociado con unos clientes, por un tiempo (sin clientes, es el '
             'general del portal para todos). Promoción del mes: rige entre sus fechas. Fin de '
             'colección / hasta agotar existencias: rige desde su fecha hasta que se archive o '
             'llegue su fecha Hasta. Nunca se suman: se aplica el mayor.')
    aplica_a = fields.Selection(
        [('persiana', 'La persiana (tela)'), ('accesorio', 'Un accesorio (motor, control, cenefa…)')],
        string='Aplica a', required=True, default='persiana', tracking=True,
        help='La persiana: va sobre el precio de lista de la tela (y lo que se suma a ella). Un '
             'accesorio: va sobre el valor de esa variable de Variables por sistema.')
    porcentaje = fields.Float(string='% descuento', digits=(5, 2), required=True, tracking=True,
                              help='15 = 15 %. Compite con los demás descuentos de la persiana o del '
                                   'accesorio: se aplica el mayor.')
    fecha_inicio = fields.Date(string='Desde', tracking=True)
    fecha_fin = fields.Date(string='Hasta', tracking=True)
    partner_ids = fields.Many2many(
        'res.partner', 'safra_precio_descuento_partner_rel', 'descuento_id', 'partner_id',
        string='Clientes', domain=DOMINIO_CLIENTES, tracking=True,
        help='Solo en Lista del cliente. Vacío: todos los clientes del portal (el descuento '
             'general). Un descuento con clientes manda sobre el general.')
    system_ids = fields.Many2many(
        'safra.system', 'safra_precio_descuento_system_rel', 'descuento_id', 'system_id',
        string='Sistemas', tracking=True, help='Vacío: todos los sistemas.')
    fabric_ids = fields.Many2many(
        'safra.fabric', 'safra_precio_descuento_fabric_rel', 'descuento_id', 'fabric_id',
        string='Telas / referencias', tracking=True,
        help='Vacío: todas las telas. Se compara con cada tela que se cobra (la más cara, o cada '
             'una en los 2 en 1); con «Combinada con», con cualquiera de las telas de la persiana.')
    # Lista de SAP (hoja «dtos mes producto»): descuento de unos colores.
    color_ids = fields.Many2many(
        'safra.fabric.color', 'safra_precio_descuento_color_rel', 'descuento_id', 'color_id',
        string='Colores', tracking=True, domain="[('fabric_id', 'in', fabric_ids)]",
        help='Vacío: todos los colores de las telas. Con colores, solo esos.')
    # Tarea 13416, punto 4 (2 en 1): descuento de una combinación de telas.
    fabric2_ids = fields.Many2many(
        'safra.fabric', 'safra_precio_descuento_fabric2_rel', 'descuento_id', 'fabric_id',
        string='Combinada con', tracking=True,
        help='2 en 1 y persianas de varias telas: el descuento aplica cuando la persiana lleva una '
             'tela de «Telas / referencias» y otra de esta lista, y va sobre las dos. Manda sobre '
             'el descuento de cada tela por separado.')
    # Reunión 13-nov: los accesorios también tienen descuento del mes o del
    # cliente (p. ej. un motor del que se quiere salir).
    variable_id = fields.Many2one(
        'safra.precio.variable', string='Accesorio', tracking=True, ondelete='cascade',
        help='Con «Aplica a: Un accesorio»: la variable de precio (Motor, Accesorio del motor, '
             'Cenefa…).')
    # 17-nov: las opciones se eligen de las que existen en Variables por
    # sistema (antes se escribía el código a mano).
    opcion_ids = fields.Many2many(
        'safra.precio.opcion', 'safra_precio_descuento_opcion_rel', 'descuento_id', 'opcion_id',
        string='Opciones', tracking=True, domain="[('variable_id', '=', variable_id)]",
        help='Con «Aplica a: Un accesorio»: las opciones con este descuento (p. ej. unos motores), '
             'de las que tienen precio en Variables por sistema. Vacío: todas las opciones del '
             'accesorio.')
    autorizado_id = fields.Many2one(
        'res.users', string='Autorizado por', tracking=True, default=lambda self: self.env.user,
        help='Quién autorizó el descuento (reunión 13-nov: seguimiento de los descuentos).')
    nota = fields.Char(string='Nota')
    active = fields.Boolean(default=True, tracking=True)

    @api.constrains('porcentaje', 'fecha_inicio', 'fecha_fin', 'tipo', 'aplica_a', 'variable_id', 'fabric_ids',
                    'color_ids', 'opcion_ids')
    def _check_descuento(self):
        for rec in self:
            if not 0 <= rec.porcentaje <= 100:
                raise ValidationError('El %% de descuento de «%s» debe estar entre 0 y 100.' % rec.name)
            if rec.tipo == 'mes' and not (rec.fecha_inicio and rec.fecha_fin):
                raise ValidationError('La promoción del mes «%s» necesita las fechas Desde y Hasta.'
                                      % rec.name)
            if rec.tipo == 'coleccion' and not rec.fecha_inicio:
                raise ValidationError('El descuento de fin de colección «%s» necesita la fecha Desde '
                                      '(desde cuándo rige, para el seguimiento).' % rec.name)
            if rec.fecha_inicio and rec.fecha_fin and rec.fecha_fin < rec.fecha_inicio:
                raise ValidationError('En «%s» la fecha Hasta es anterior a Desde.' % rec.name)
            if rec.opcion_ids.filtered(lambda o: o.variable_id != rec.variable_id):
                raise ValidationError('En «%s» las opciones deben ser del accesorio %s.'
                                      % (rec.name, rec.variable_id.name or ''))
            ajenos = rec.color_ids.filtered(lambda c: rec.fabric_ids and c.fabric_id not in rec.fabric_ids)
            if ajenos:
                raise ValidationError('En «%s» el color %s no es de las telas del descuento.'
                                      % (rec.name, ', '.join(ajenos.mapped('name'))))

    # Al importar la lista exportada (o editarla en pantalla), quien cambia el
    # descuento queda como quien lo autorizó, salvo que el archivo lo diga.
    CAMPOS_AUTORIZACION = ('porcentaje', 'fecha_inicio', 'fecha_fin', 'tipo', 'partner_ids',
                           'system_ids', 'fabric_ids', 'color_ids', 'fabric2_ids', 'variable_id',
                           'opcion_ids', 'active')

    @api.model
    def _ids_m2m(self, comandos):
        """Ids de un valor de many2many que trae la importación ([(6, 0, ids)]
        o [(4, id)]); None si trae otra cosa."""
        ids = []
        for comando in comandos or []:
            if comando[0] == 6:
                ids = list(comando[2])
            elif comando[0] == 4:
                ids.append(comando[1])
            else:
                return None
        return ids

    def _colores_de_las_telas(self, vals):
        """Los colores del descuento, de sus telas (ver safra.fabric.color
        _de_las_telas)."""
        colores = self._ids_m2m(vals.get('color_ids'))
        if not colores:
            return vals
        telas = self._ids_m2m(vals['fabric_ids']) if 'fabric_ids' in vals else self.fabric_ids.ids
        if not telas:
            return vals
        colores = self.env['safra.fabric.color'].browse(colores)._de_las_telas(self.env['safra.fabric'].browse(telas))
        return dict(vals, color_ids=[(6, 0, colores.ids)])

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._colores_de_las_telas(vals) for vals in vals_list])

    def write(self, vals):
        if 'autorizado_id' not in vals and any(c in vals for c in self.CAMPOS_AUTORIZACION):
            vals = dict(vals, autorizado_id=self.env.user.id)
        if vals.get('color_ids') and len(self) == 1:
            vals = self._colores_de_las_telas(vals)
        return super().write(vals)

    @api.onchange('variable_id')
    def _onchange_variable_id(self):
        self.opcion_ids = self.opcion_ids.filtered(lambda o: o.variable_id == self.variable_id)

    @api.onchange('tipo')
    def _onchange_tipo(self):
        if self.tipo != 'cliente':
            self.partner_ids = False

    @api.model
    def _modo(self):
        # Reunión 13-nov: los descuentos no se suman, se aplica el mayor.
        modo = self.env['ir.config_parameter'].sudo().get_param('safra.descuento_modo')
        return modo if modo in dict(MODOS_DESCUENTO) else 'mayor'

    def _especificidad(self, fabric=None, color=None, acc=None, system=None, telas=None):
        """Entre descuentos del mismo tipo manda el más específico: la
        combinación de telas (2 en 1), luego el de unos colores, el de unas
        telas y por último el general (en los accesorios, el de la opción
        sobre el de toda la variable); a igual nivel, el mayor. Con telas
        (ajuste 16), la línea del color cuenta como de unos colores y la de
        la tela como de unas telas."""
        self.ensure_one()
        if self.aplica_a == 'accesorio':
            if self.accesorio_ids and acc:
                return 1 if self._linea_accesorio(*acc).opcion_id else 0
            return 1 if self.opcion_ids else 0
        if self.linea_ids and not self.fabric2_ids:
            linea = self._linea_tela(fabric, color, system, telas)
            return 3 if linea.fabric2_id else 2 if linea.color_id else 1
        return 3 if self.fabric2_ids else 2 if self.color_ids else 1 if self.fabric_ids else 0

    def _linea_tela(self, fabric, color, system=None, telas=None):
        """Reunión 20-nov (ajuste 16): la línea de la lista de telas del
        descuento para esa tela y color (la del color manda sobre la de toda
        la tela). 25-nov: y para el sistema (la del sistema manda sobre la
        de todos). 25-nov (Safra): la línea con «Combinada con» es de la
        combinación 2 en 1: aplica si la persiana (`telas`: [(tela, color)])
        lleva su tela y color y, en otro espacio, la tela combinada (y su
        «Color combinado», si la línea lo tiene); va sobre las dos telas y
        manda sobre la línea de cada tela sola."""
        self.ensure_one()
        telas = telas or ([(fabric, color)] if fabric else [])

        def combinada(l):
            for i, (tela_a, color_a) in enumerate(telas):
                if tela_a == l.fabric_id and (not l.color_id or color_a == l.color_id) and any(
                        j != i and tela_b == l.fabric2_id and (not l.color2_id or color_b == l.color2_id)
                        for j, (tela_b, color_b) in enumerate(telas)):
                    return True
            return False

        lineas = self.linea_ids.filtered(lambda l: (
            (not l.system_id or system is None or l.system_id == system)
            and (combinada(l) if l.fabric2_id else
                 l.fabric_id == fabric and (not l.color_id or l.color_id == color))))
        return lineas.sorted(lambda l: (not l.fabric2_id, not l.color_id, not l.color2_id, not l.system_id))[:1]

    def _porcentaje_para(self, fabric=None, color=None, acc=None, system=None, telas=None):
        """% del descuento para la tela (o el accesorio `acc`): el de su línea
        si el descuento trae lista de telas (o de accesorios); si no, el del
        descuento."""
        self.ensure_one()
        if self.accesorio_ids and acc:
            linea = self._linea_accesorio(*acc)
            if linea:
                return linea.porcentaje
        if self.linea_ids and not self.fabric2_ids and fabric is not None:
            linea = self._linea_tela(fabric, color, system, telas)
            if linea:
                return linea.porcentaje
        return self.porcentaje

    def _aplica_a(self, fabric, color, telas, system=None):
        """¿El descuento es de esta persiana? `fabric`/`color`: la tela con
        que se cobra; `telas`: [(tela, color)] de la persiana."""
        self.ensure_one()
        if self.linea_ids and not self.fabric2_ids:
            # Ajuste 16: con lista de telas, solo las telas de la lista.
            return bool(self._linea_tela(fabric, color, system, telas))
        if self.fabric2_ids:
            # Una tela de cada lista, en espacios distintos de la persiana.
            for i, (tela_a, color_a) in enumerate(telas):
                if tela_a not in self.fabric_ids or (self.color_ids and color_a not in self.color_ids):
                    continue
                if any(j != i and tela_b in self.fabric2_ids for j, (tela_b, _c) in enumerate(telas)):
                    return True
            return False
        if self.fabric_ids and fabric not in self.fabric_ids:
            return False
        return not self.color_ids or color in self.color_ids

    @api.model
    def _vigentes(self, aplica_a, system, fecha):
        return self.sudo().search([('aplica_a', '=', aplica_a)]).filtered(lambda r: (
            (not r.fecha_inicio or r.fecha_inicio <= fecha)
            and (not r.fecha_fin or r.fecha_fin >= fecha)
            and (not r.system_ids or system in r.system_ids)))

    @api.model
    def _escoger(self, reglas, partner, propio=0.0, origen_propio='del mes (lista base)', fabric=None, color=None,
                 acc=None, system=None, telas=None):
        """(%, origen) entre los descuentos que aplican: uno por grupo (el más
        específico y, a igual nivel, el mayor) y el propio (lista base); se
        aplica uno solo: el mayor o, en modo prioridad, el primero del orden
        de Precios › Orden de los descuentos."""
        clientes = (partner | partner.commercial_partner_id) if partner else self.env['res.partner']
        # 25-nov: la promoción del mes con lista (de telas o de accesorios)
        # compite aparte de las demás promociones del mes, como antes la
        # columna «% promoción del mes» de la lista base: entre ellas se
        # aplica el mayor, no la más específica.
        mes = reglas.filtered(lambda r: r.tipo == 'mes')
        mes_lista = mes.filtered(lambda r: r.linea_ids or r.accesorio_ids)
        grupos = (
            ('cliente', 'del cliente', reglas.filtered(lambda r: r.tipo == 'cliente' and r.partner_ids & clientes)),
            ('general', 'general', reglas.filtered(lambda r: r.tipo == 'cliente' and not r.partner_ids)),
            ('mes', 'del mes', mes - mes_lista),
            ('coleccion', 'de fin de colección', reglas.filtered(lambda r: r.tipo == 'coleccion')),
            ('lista_base', 'del mes', mes_lista),
        )
        candidatos = []
        for code, origen, grupo in grupos:
            if grupo:
                regla = max(grupo, key=lambda r: (r._especificidad(fabric, color, acc, system, telas),
                                                  r._porcentaje_para(fabric, color, acc, system, telas)))
                candidatos.append((regla._porcentaje_para(fabric, color, acc, system, telas),
                                   '%s (%s)' % (origen, regla.name), code))
        if propio:
            candidatos.append((propio, origen_propio, 'lista_base'))
        if not candidatos:
            return 0.0, ''
        if self._modo() == 'mayor':
            elegido = max(candidatos, key=lambda c: c[0])
        else:
            orden = self.env['safra.precio.descuento.orden']._orden()
            elegido = min(candidatos, key=lambda c: orden.index(c[2]))
        return elegido[0], elegido[1]

    @api.model
    def _elegir(self, partner, system, fabric, fecha, lista_pct=0.0, color=None, telas=None):
        """(%, origen) del descuento de la tela de la persiana. `color`: el
        color de la tela con que se cobra; `telas`: [(tela, color)] de la
        persiana (combinaciones 2 en 1)."""
        color = color or self.env['safra.fabric.color']
        telas = telas or [(fabric, color)]
        reglas = self._vigentes('persiana', system, fecha).filtered(
            lambda r: r._aplica_a(fabric, color, telas, system))
        return self._escoger(reglas, partner, lista_pct, fabric=fabric, color=color, system=system, telas=telas)

    @api.model
    def _elegir_accesorio(self, partner, system, linea, fecha):
        """(%, origen) del descuento de un adicional: el de la opción en
        Variables por sistema (lista base) o el del mes, del cliente o de fin
        de colección del accesorio; el mayor (reunión 13-nov). Un descuento
        con lista de accesorios (24-nov) aplica con la línea del accesorio; sin
        lista ni Accesorio, a todos los accesorios."""
        valor = (linea.opcion_valor or '').strip()
        acc = (system, linea.variable_id, valor)
        reglas = self._vigentes('accesorio', system, fecha).filtered(lambda r: (
            bool(r._linea_accesorio(*acc)) if r.accesorio_ids else (
                (not r.variable_id or r.variable_id == linea.variable_id)
                and (not r.opcion_ids or valor in r.opcion_ids.mapped('valor')))))
        return self._escoger(reglas, partner, linea.descuento or 0.0, 'de la opción', acc=acc)

    @api.model
    def _avisar_vencimientos(self):
        """Reunión 13-nov: el asesor renegocia con el cliente antes de que se
        venza su lista. Acción planificada diaria: actividad al comercial del
        cliente (o a quien autorizó) cuando faltan los días de Ajustes."""
        dias = int(self.env['ir.config_parameter'].sudo().get_param('safra.aviso_vencimiento_dias', 30) or 0)
        if dias <= 0:
            return
        hoy = self.env['safra.quote']._hoy_colombia()
        resumen = 'Renegociar: vence la lista del cliente'
        for rec in self.sudo().search([('tipo', '=', 'cliente'), ('partner_ids', '!=', False),
                                       ('fecha_fin', '>=', hoy),
                                       ('fecha_fin', '<=', hoy + relativedelta(days=dias))]):
            usuarios = (rec.partner_ids.mapped('user_id')
                        | rec.partner_ids.mapped('commercial_partner_id.user_id'))
            usuarios = usuarios.filtered('active') or rec.autorizado_id
            for usuario in usuarios:
                if rec.activity_ids.filtered(lambda a: a.summary == resumen and a.user_id == usuario):
                    continue
                rec.activity_schedule(
                    'mail.mail_activity_data_todo', date_deadline=rec.fecha_fin, user_id=usuario.id,
                    summary=resumen,
                    note='El descuento «%s» (%s) de %s vence el %s.' % (
                        rec.name, porcentaje(rec.porcentaje), ', '.join(rec.partner_ids.mapped('name')),
                        rec.fecha_fin.strftime('%d/%m/%Y')))


class SafraPrecioOpcion(models.Model):
    """17-nov: las opciones con precio (motores, controles, cenefas…), una
    por accesorio y código, sin repetir por sistema ni por mes. Se arma sola
    desde Variables por sistema; los descuentos de accesorios las eligen de
    aquí en vez de escribir el código."""
    _name = 'safra.precio.opcion'
    _description = 'Opción de un accesorio con precio'
    _order = 'variable_id, name'
    _rec_names_search = ['name', 'valor']

    variable_id = fields.Many2one('safra.precio.variable', string='Accesorio', required=True,
                                  ondelete='cascade', index=True)
    valor = fields.Char(string='Código', required=True, index=True,
                        help='El código de la opción en Variables por sistema (lo que guarda el portal).')
    name = fields.Char(string='Opción', required=True)
    # 19-nov: dónde la ofrece hoy el portal, para el desplegable de la
    # opción en Variables por sistema (se arma solo; ver _sincronizar).
    system_ids = fields.Many2many('safra.system', 'safra_precio_opcion_system_rel', 'opcion_id', 'system_id',
                                  string='Sistemas que la ofrecen')
    field_ids = fields.Many2many('safra.field', 'safra_precio_opcion_field_rel', 'opcion_id', 'field_id',
                                 string='Campos del cotizador')
    _variable_valor_uniq = models.Constraint('UNIQUE(variable_id, valor)',
                                             'La opción ya existe en ese accesorio.')

    @api.depends('name', 'valor')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = rec.name if rec.name == rec.valor else '%s (%s)' % (rec.name, rec.valor)

    @api.model
    def _search_display_name(self, operator, value):
        # 24-nov: al importar la lista de accesorios la opción llega como se
        # exportó, «Nombre (código)».
        dominio = super()._search_display_name(operator, value)
        if operator not in ('=', 'in'):
            return dominio
        for texto in ([value] if isinstance(value, str) else value or []):
            partes = re.match(r'^(.*) \(([^()]+)\)$', texto) if isinstance(texto, str) else None
            if partes:
                dominio |= Domain('name', '=', partes.group(1)) & Domain('valor', '=', partes.group(2))
        return dominio

    @api.model
    def _registrar(self, lineas):
        """Crea las opciones de las filas de Variables por sistema que aún no
        están (por accesorio y código)."""
        lineas = lineas.filtered(lambda l: l.variable_id and (l.opcion_valor or '').strip())
        if not lineas:
            return
        Opcion = self.sudo()
        existentes = {(o.variable_id.id, o.valor) for o in Opcion.search([('variable_id', 'in', lineas.variable_id.ids)])}
        nuevas = {}
        for linea in lineas:
            clave = (linea.variable_id.id, linea.opcion_valor.strip())
            if clave not in existentes and clave not in nuevas:
                nuevas[clave] = {'variable_id': clave[0], 'valor': clave[1],
                                 'name': (linea.opcion or '').strip() or clave[1]}
        Opcion.create(list(nuevas.values()))

    @api.model
    def _sincronizar(self, systems=None):
        """Deja en el catálogo las opciones que el portal ofrece en cada
        sistema (referencias de la categoría, opciones del campo, «Sí» en las
        casillas, * en la unificación), con sus sistemas y campos. Una opción
        que un sistema deja de ofrecer sale de ese sistema, pero no se borra
        (la pueden usar filas o descuentos)."""
        systems = (systems or self.env['safra.system'].search([])).sudo()
        Opcion = self.sudo()
        ofrecidas = {}
        for system in systems:
            for variable, field in system._variables_precio():
                # En Referencias la etiqueta del portal se repite («Blanco»):
                # el catálogo lleva la referencia y el nombre de la línea.
                # Si dos líneas quedan con el mismo nombre (mismo producto,
                # guardadas por su línea «ref-<id>»), se agrega la etiqueta.
                nombres = {}
                if field.field_type == 'ref_categoria' and field.ref_category_id:
                    lineas = {v: linea for v, _e, linea in (
                        self.env['safra.validation.rule.prompt']._opciones_referencia(
                            field.ref_category_id, system, con_linea=True) or [])}
                    nombres = {v: linea._nombre_completo() for v, linea in lineas.items()}
                    veces = Counter(nombres.values())
                    nombres = {v: lineas[v]._nombre_completo(con_etiqueta=True)
                               if veces[n] > 1 else n for v, n in nombres.items()}
                for valor, etiqueta in system._opciones_precio_variable(variable, field):
                    valor = str(valor or '').strip()
                    if not valor:
                        continue
                    nombre = nombres.get(valor) or str(etiqueta or '').strip() or valor
                    if valor.startswith(ETIQUETA):
                        nombre = '%s (por etiqueta)' % etiqueta
                    o = ofrecidas.setdefault((variable.id, valor), {
                        'name': nombre, 'systems': set(), 'fields': set()})
                    o['systems'].add(system.id)
                    o['fields'].add(field.id)
        existentes = {(o.variable_id.id, o.valor): o for o in Opcion.search([])}
        nuevas = []
        for clave, o in ofrecidas.items():
            if clave not in existentes:
                nuevas.append({'variable_id': clave[0], 'valor': clave[1], 'name': o['name'],
                               'system_ids': [(6, 0, sorted(o['systems']))],
                               'field_ids': [(6, 0, sorted(o['fields']))]})
        Opcion.create(nuevas)
        for clave, opcion in existentes.items():
            o = ofrecidas.get(clave, {'systems': set(), 'fields': set()})
            sistemas = (set(opcion.system_ids.ids) - set(systems.ids)) | o['systems']
            campos = set(opcion.field_ids.ids) | o['fields']
            vals = {}
            if sistemas != set(opcion.system_ids.ids):
                vals['system_ids'] = [(6, 0, sorted(sistemas))]
            if campos != set(opcion.field_ids.ids):
                vals['field_ids'] = [(6, 0, sorted(campos))]
            if o.get('name') and o['name'] != opcion.name:
                vals['name'] = o['name']
            if vals:
                opcion.write(vals)

    @api.model
    def _programar_sincronizacion(self):
        """Cambió algo de lo que arma las opciones del portal (referencias,
        opciones de los campos, campos del sistema): el catálogo se pone al día
        enseguida en segundo plano, una vez por transacción."""
        datos = self.env.cr.precommit.data
        if datos.get('safra_opciones_precio') or self.env.context.get('install_mode'):
            return
        datos['safra_opciones_precio'] = True
        cron = self.env.ref('website_quotes_safra.cron_sincronizar_opciones_precio', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()


class SafraOpcionesPortalOrigen(models.AbstractModel):
    """Los modelos de los que salen las opciones del portal avisan al
    catálogo de opciones con precio cuando cambian."""
    _name = 'safra.precio.opcion.origen'
    _description = 'Origen de las opciones con precio'

    @api.model_create_multi
    def create(self, vals_list):
        res = super().create(vals_list)
        self.env['safra.precio.opcion']._programar_sincronizacion()
        return res

    def write(self, vals):
        res = super().write(vals)
        self.env['safra.precio.opcion']._programar_sincronizacion()
        return res

    def unlink(self):
        res = super().unlink()
        self.env['safra.precio.opcion']._programar_sincronizacion()
        return res


class SafraFabricOpcionOrigen(models.Model):
    _name = 'safra.fabric'
    _inherit = ['safra.fabric', 'safra.precio.opcion.origen']


class SafraFabricColorOpcionOrigen(models.Model):
    _name = 'safra.fabric.color'
    _inherit = ['safra.fabric.color', 'safra.precio.opcion.origen']


class SafraFieldOpcionOrigen(models.Model):
    _name = 'safra.field'
    _inherit = ['safra.field', 'safra.precio.opcion.origen']


class SafraFieldOptionOpcionOrigen(models.Model):
    _name = 'safra.field.option'
    _inherit = ['safra.field.option', 'safra.precio.opcion.origen']


class SafraSystemFieldOpcionOrigen(models.Model):
    _name = 'safra.system.field'
    _inherit = ['safra.system.field', 'safra.precio.opcion.origen']


class SafraSystemFieldOptionOpcionOrigen(models.Model):
    _name = 'safra.system.field.option'
    _inherit = ['safra.system.field.option', 'safra.precio.opcion.origen']


class SafraPrecioVariableOpcionOrigen(models.Model):
    _name = 'safra.precio.variable'
    _inherit = ['safra.precio.variable', 'safra.precio.opcion.origen']


class SafraPrecioVariableLineaCalculo(models.Model):
    _inherit = 'safra.precio.variable.linea'

    @api.model
    def _valores_iniciales(self, system, variable, opcion):
        """Cantidad y condición con que nace la opción (plantilla de Safra):
        laterales del Cover Light, alto del bolsillo y cuándo aplica el
        recargo por tubo. Las escuadras toman la Cantidad del catálogo
        (reunión 20-nov)."""
        res = super()._valores_iniciales(system, variable, opcion)
        code, texto = variable.code, normalizar(opcion)
        if code == 'cover_light':
            laterales = {'1': 'alto', '2': '2 * alto', '3': '2 * alto + ancho'}
            n = next((d for d in texto if d.isdigit()), None)
            if n in laterales:
                res['formula_cantidad'] = laterales[n]
        elif code == 'bolsillo':
            cm = ''.join(d for d in texto if d.isdigit() or d == '.').strip('.')
            if cm:
                res['formula_cantidad'] = '2 * %s * ancho' % ('%g' % (float(cm) / 100))
        elif code == 'recargo_tubo':
            for clave, condicion in CONDICION_TUBO.items():
                if clave in texto:
                    res['condicion'] = condicion
        return res

    @api.model
    def _vigentes(self, system, fecha):
        """Variables del sistema que rigen en `fecha`, primero las del
        sistema. 20-nov (Safra): las filas sin sistema aplican a todos los
        sistemas que tienen el campo, salvo las opciones que el sistema tiene
        (misma variable, campo y código), aunque allí no apliquen. 02-dic:
        cada opción toma su fila más reciente; entre la del sistema y la sin
        sistema manda la de vigencia más reciente (a igual vigencia, la del
        sistema)."""
        propias, generales = self._propias_y_generales(system, fecha)
        return (propias + generales).filtered('aplica')

    @api.model
    def _propias_y_generales(self, system, fecha):
        """(filas del sistema, filas sin sistema) que rigen en `fecha`, sin
        repetir opción: en cada opción, la fila sin sistema solo queda si es
        de una vigencia más reciente que la del sistema (o el sistema solo la
        tiene para más adelante)."""
        propias = self._bloque([('system_id', '=', system.id)], fecha)
        generales = self._bloque([('system_id', '=', False)], fecha)
        if not generales:
            return propias, generales
        campos = system.mapping_ids.filtered('active').field_id
        generales = generales.filtered(lambda l: not l.field_id or l.field_id in campos)
        rango = lambda l: (l._cubre(fecha), l.vigencia_orden if l._cubre(fecha) else -l.vigencia_orden)
        mejor_propia = {}
        for linea in propias:
            clave = linea._clave_opcion()
            mejor_propia[clave] = max(mejor_propia.get(clave, rango(linea)), rango(linea))
        mejor_general = {}
        for linea in generales:
            clave = linea._clave_opcion()
            mejor_general[clave] = max(mejor_general.get(clave, rango(linea)), rango(linea))
        gana_general = {c for c, r in mejor_general.items() if c in mejor_propia and r > mejor_propia[c]}
        propias = propias.filtered(lambda l: l._clave_opcion() not in gana_general)
        generales = generales.filtered(
            lambda l: l._clave_opcion() not in mejor_propia or l._clave_opcion() in gana_general)
        return propias, generales

    @api.model
    def _bloque(self, dominio, fecha):
        """Las filas de `dominio` que rigen en `fecha` (también las que no
        aplican). 02-dic: cada opción (variable, campo y código) toma su fila
        de la vigencia más reciente que cubre la fecha; una fila nueva de
        otra vigencia ya no deja sin precio a las demás opciones (una opción
        que empieza después todavía no cobra). Si ninguna fila cubre la fecha
        (reunión 20-nov, ajuste 15), cada opción toma su siguiente vigencia."""
        Linea = self.sudo()
        dia = dia_vigencia(fecha)
        filas = Linea.search(dominio, order='vigencia_orden desc, id')
        vigente, siguiente = {}, {}
        for linea in filas:
            clave = linea._clave_opcion()
            if linea._cubre(fecha):
                vigente.setdefault(clave, linea.vigencia_orden)
            elif linea.vigencia_orden > dia:
                siguiente[clave] = linea.vigencia_orden
        orden = vigente or siguiente
        return filas.filtered(lambda l: orden.get(l._clave_opcion()) == l.vigencia_orden and (
            l._cubre(fecha) or not vigente))

    def _elegida(self, campos, system=None):
        """La persiana eligió esta opción: el campo tiene su valor (las
        variables sin campo son del sistema y siempre se revisan). `system`:
        el de la persiana (las filas sin sistema aplican a todos)."""
        self.ensure_one()
        if not self.field_id:
            return True
        valor = campos.get(self.field_id.code)
        if self.field_id.field_type == 'boolean':
            return bool(valor) and str(valor).strip().lower() not in ('0', 'false', 'no')
        if valor in (None, False, ''):
            return False
        if hasattr(valor, 'id'):
            valor = valor.id
        opcion = (self.opcion_valor or '').strip()
        if opcion == CUALQUIER_VALOR:
            return bool(str(valor).strip())
        if opcion.startswith(ETIQUETA):
            # 20-nov (Safra): la fila por etiqueta cobra cualquier línea de
            # Referencias con esa etiqueta (p. ej. «Perfil Cuadrado»).
            etiqueta = normalizar(opcion[len(ETIQUETA):])
            return any(normalizar(c.etiqueta) == etiqueta for c in self.env['safra.fabric.color'].sudo()
                       ._lineas_desde_valor(str(valor).strip(), self.field_id, system or self.system_id))
        return str(valor).strip() == opcion

    def _nombre(self):
        self.ensure_one()
        opcion = (self.opcion or '').strip()
        if not opcion or normalizar(opcion) == normalizar('Sí') or opcion == self.opcion_valor == '1':
            return self.variable_id.name
        return '%s (%s)' % (self.variable_id.name, opcion)


def variables_precio(precio_tela, cantidad_cobrada, area, saltos_unificacion=0):
    """Variables propias de las fórmulas de precio (además de las de
    Validaciones). Cada una va en la ayuda (views/safra_ayuda_formulas.xml)."""
    return {
        'precio_tela': precio_tela,
        'cantidad_cobrada': cantidad_cobrada,
        'area': area,
        # Reunión 13-nov: la unificación de mando se cobra por salto de tubo.
        'saltos_unificacion': saltos_unificacion,
        'redondear': redondear,
        'redondear_mas': redondear_mas,
        'redondear_menos': redondear_menos,
    }


class SafraPrecioVariableLineaOpcion(models.Model):
    _inherit = 'safra.precio.variable.linea'

    # 19-nov: la opción se elige de las que ofrece el portal en el sistema y
    # el campo (p. ej. los motores de Referencias); el código lo llena solo.
    # Importar sigue usando «Código de la opción».
    opcion_id = fields.Many2one(
        'safra.precio.opcion', string='Opción del portal',
        compute='_compute_opcion_id', inverse='_inverse_opcion_id',
        domain="[('variable_id', '=', variable_id), ('system_ids', 'in', opcion_system_ids), ('field_ids', 'in', field_id)]",
        help='Las opciones que el portal ofrece en el sistema para el campo elegido (las '
             'referencias de la categoría o las opciones del campo; sin sistema, las de todos los '
             'sistemas). Al elegirla se llenan el '
             'código y el nombre de la opción. En Unificación Mando la única es «Por salto de '
             'tubo» (*) y queda fija.')
    variable_field_ids = fields.Many2many(related='variable_id.field_ids', string='Campos de la variable')
    opcion_system_ids = fields.Many2many('safra.system', string='Sistemas de la opción',
                                         compute='_compute_opcion_system_ids')

    @api.depends('system_id')
    def _compute_opcion_system_ids(self):
        todos = self.env['safra.system'].search([])
        for rec in self:
            rec.opcion_system_ids = rec.system_id or todos

    @api.depends('variable_id', 'opcion_valor')
    def _compute_opcion_id(self):
        # 20-nov: en la pestaña del Catálogo de variables la variable es el
        # registro en edición (id temporal): se busca por su id real.
        Opcion = self.env['safra.precio.opcion']
        claves = {(r.variable_id._origin.id, (r.opcion_valor or '').strip()) for r in self
                  if r.variable_id._origin and (r.opcion_valor or '').strip()}
        opciones = {}
        if claves:
            for o in Opcion.search([('variable_id', 'in', list({c[0] for c in claves})),
                                    ('valor', 'in', list({c[1] for c in claves}))]):
                opciones[(o.variable_id.id, o.valor)] = o
        for rec in self:
            rec.opcion_id = opciones.get((rec.variable_id._origin.id, (rec.opcion_valor or '').strip()), Opcion)

    def _inverse_opcion_id(self):
        for rec in self:
            if rec.opcion_id:
                if (rec.opcion_valor or '').strip() != rec.opcion_id.valor:
                    rec.write({'opcion_valor': rec.opcion_id.valor, 'opcion': rec.opcion_id.name})
            elif rec.opcion_valor and rec.field_id and not rec.opcion_fija:
                rec.opcion_valor = False

    @api.onchange('opcion_id')
    def _onchange_opcion_id(self):
        if self.opcion_id:
            self.opcion_valor = self.opcion_id.valor
            self.opcion = self.opcion_id.name

    @api.onchange('variable_id', 'system_id')
    def _onchange_variable_campo(self):
        """El campo sale de la variable y de los campos activos del sistema:
        si solo hay uno, queda elegido. La opción elegida que ya no es del
        sistema o de la variable se quita."""
        # En la pestaña del Catálogo de variables la variable, el campo y el
        # sistema llegan como registros en edición: se comparan los reales.
        variable, campo, system = self.variable_id._origin, self.field_id._origin, self.system_id._origin
        campos_variable = self.variable_id.field_ids._origin
        if variable:
            activos = system.mapping_ids.filtered('active').field_id if system else campos_variable
            if campo and (campo not in campos_variable or campo not in activos):
                self.field_id = campo = self.env['safra.field']
            if not campo:
                campos = campos_variable & activos
                if len(campos) == 1:
                    self.field_id = campo = campos
        valor = (self.opcion_valor or '').strip()
        if valor:
            opcion = self.env['safra.precio.opcion'].search(
                [('variable_id', '=', variable.id), ('valor', '=', valor)], limit=1)
            if not opcion or campo not in opcion.field_ids or (system and system not in opcion.system_ids):
                self._quitar_opcion()
        if self.field_id.code in CAMPOS_CUALQUIER_VALOR:
            self._onchange_opcion_fija()

    @api.onchange('field_id')
    def _onchange_campo_quita_opcion(self):
        """Otro campo: la opción se vuelve a elegir (varios campos ofrecen las
        mismas, p. ej. los perfiles)."""
        if self.field_id.code in CAMPOS_CUALQUIER_VALOR:
            self._onchange_opcion_fija()
        elif (self.opcion_valor or '').strip():
            self._quitar_opcion()

    def _quitar_opcion(self):
        # El nombre era el de esa opción: se va con ella.
        self.opcion_valor = False
        self.opcion = False

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('import_file'):
            return self._crear_importando(vals_list)
        lineas = super().create(vals_list)
        self.env['safra.precio.opcion']._registrar(lineas)
        return lineas

    def _crear_importando(self, vals_list):
        """25-nov (Safra): al importar un Excel sin la columna id (p. ej. la
        plantilla con las variables sin sistema que dejó «Preparar
        vigencia» en 0), la fila que ya existe (sistema, vigencia, variable,
        campo, código y opción) se actualiza en lugar de chocar con ella. Si
        el mismo archivo repite una fila, sigue saliendo el aviso."""
        filas, nuevos = [], []
        for vals in vals_list:
            desde = self._vals_vigencia(vals, crear=True)['fecha_desde'] \
                if vals.get('vigencia') or vals.get('fecha_desde') else None
            fila = self.search([
                ('system_id', '=', vals.get('system_id') or False), ('fecha_desde', '=', desde),
                ('variable_id', '=', vals.get('variable_id')), ('field_id', '=', vals.get('field_id') or False),
                ('opcion_valor', '=', vals.get('opcion_valor') or False),
                ('opcion', '=', vals.get('opcion') or False)], limit=1) if desde else None
            if fila:
                fila.write(vals)
                filas.append(fila)
            else:
                filas.append(len(nuevos))
                nuevos.append(vals)
        creados = self.with_context(import_file=False).create(nuevos) if nuevos else self.browse()
        return self.browse([f.id if isinstance(f, models.BaseModel) else creados[f].id for f in filas])

    def write(self, vals):
        res = super().write(vals)
        if {'variable_id', 'opcion_valor', 'opcion'} & set(vals):
            self.env['safra.precio.opcion']._registrar(self)
        return res


class SafraPrecioVariableLineaGeneral(models.Model):
    """20-nov (Safra): las filas sin sistema se ven en la pestaña Variables de
    cada sistema, con lo que pasa con ellas en ese sistema."""
    _inherit = 'safra.precio.variable.linea'

    en_sistema = fields.Selection(
        [('cobra', 'Cobra en este sistema'), ('reemplazada', 'La reemplaza la fila del sistema'),
         ('no_aplica', 'No aplica'), ('anterior', 'Vigencia anterior'), ('futura', 'Vigencia futura')],
        string='En este sistema', compute='_compute_en_sistema',
        help='Lo que pasa hoy con esta fila (sin sistema) en el sistema que se está viendo.')

    @api.depends_context('sistema_actual')
    @api.depends('vigencia_orden', 'aplica', 'variable_id', 'field_id', 'opcion_valor')
    def _compute_en_sistema(self):
        system = self.env['safra.system'].browse(self.env.context.get('sistema_actual') or [])
        if not system:
            self.en_sistema = False
            return
        hoy = self.env['safra.quote']._hoy_colombia()
        mes = dia_vigencia(hoy)
        # 02-dic: cada opción toma su fila más reciente.
        rigen = self._bloque([('system_id', '=', False)], hoy)
        _propias, generales = self._propias_y_generales(system, hoy)
        for rec in self:
            if rec.system_id:
                rec.en_sistema = False
            elif rec not in rigen:
                rec.en_sistema = 'futura' if rec.vigencia_orden > mes else 'anterior'
            elif rec not in generales and (not rec.field_id or rec.field_id in system.mapping_ids.filtered(
                    'active').field_id):
                rec.en_sistema = 'reemplazada'
            else:
                rec.en_sistema = 'cobra' if rec.aplica else 'no_aplica'


class SafraSystemVariablesGenerales(models.Model):
    _inherit = 'safra.system'

    precio_variable_general_ids = fields.Many2many(
        'safra.precio.variable.linea', string='Variables de todos los sistemas',
        compute='_compute_precio_variable_general_ids',
        help='Las filas sin sistema de Variables por sistema que aplican a este sistema (las de '
             'sus campos y las que no dependen de un campo).')

    precio_variables_generales_html = fields.Html(
        string='Variables de todos los sistemas', compute='_compute_precio_variable_general_ids',
        sanitize=False)

    def _compute_precio_variable_general_ids(self):
        # La tabla se arma aquí: la lista de la pestaña no puede mandar el
        # sistema a «En este sistema» (el navegador quita ese contexto).
        generales = self.env['safra.precio.variable.linea'].sudo().search(
            [('system_id', '=', False)], order='vigencia_orden desc, variable_sequence, variable_id, sequence, id')
        estados = dict(generales._fields['en_sistema']._description_selection(self.env))
        colores = {'cobra': 'text-bg-success', 'reemplazada': 'text-bg-warning'}
        for system in self:
            campos = system.mapping_ids.filtered('active').field_id
            filas = generales.filtered(lambda l: not l.field_id or l.field_id in campos)
            system.precio_variable_general_ids = filas
            if not filas:
                system.precio_variables_generales_html = Markup(
                    '<p class="text-muted mb-0">No hay filas sin sistema que apliquen a este sistema.</p>')
                continue
            html = []
            for linea in filas.with_context(sistema_actual=system._origin.id or system.id):
                estado = linea.en_sistema
                valor = porcentaje(linea.valor or 0.0) if linea.forma_cobro in FORMAS_PCT else pesos(linea.valor or 0.0)
                html.append(Markup(
                    '<tr class="%s"><td>%s</td><td>%s</td><td>%s</td><td class="text-end">%s</td>'
                    '<td class="text-end">%s</td><td>%s</td><td><span class="badge rounded-pill %s">%s</span></td></tr>') % (
                    '' if estado == 'cobra' else 'text-muted', linea.variable_id.name, linea.opcion or '',
                    dict(linea._fields['forma_cobro']._description_selection(self.env)).get(linea.forma_cobro, ''),
                    valor, porcentaje(linea.descuento) if linea.descuento else '',
                    linea.vigencia_nombre or linea.vigencia, colores.get(estado, 'text-bg-light'),
                    estados.get(estado, '')))
            system.precio_variables_generales_html = Markup(
                '<table class="table table-sm mb-0"><thead><tr><th>Variable</th><th>Opción</th><th>Se cobra</th>'
                '<th class="text-end">Valor</th><th class="text-end">%% descuento</th><th>Vigencia</th>'
                '<th>En este sistema</th></tr></thead><tbody>%s</tbody></table>') % Markup('').join(html)

    def action_variables_generales(self):
        """Las filas sin sistema en Variables por sistema, para editarlas."""
        action = self.env['ir.actions.act_window']._for_xml_id(
            'website_quotes_safra.action_safra_precio_variable_linea')
        action['context'] = {'search_default_todos_sistemas': 1, 'search_default_g_variable': 1}
        action['name'] = 'Variables de todos los sistemas'
        return action


class SafraQuoteLinePrecio(models.Model):
    _inherit = 'safra.quote.line'

    # Matriz, fila 3 y reunión 13-nov: con Exhibición el asesor digita un
    # descuento que se suma al que ya tiene la tela (la suma, máximo 70 %, con
    # aprobación de Gerencia comercial), y uno adicional para el motor que se
    # suma al del modelo (tope de su opción o de Ajustes).
    exhibicion_descuento = fields.Float(
        string='% descuento de exhibición', digits=(5, 2),
        help=EXHIBICION_AYUDA)
    exhibicion_descuento_motor = fields.Float(
        string='% adicional del motor (exhibición)', digits=(5, 2),
        help='Se suma al descuento del modelo de motor.')
    # Informe «Persianas de exhibición» (fila 3).
    aprobacion_comercial = fields.Selection(related='quote_id.aprobacion_comercial',
                                            string='Aprobación comercial')
    precio_lista = fields.Float(string='Precio antes del descuento', digits=(12, 0), readonly=True)
    descuento_pct = fields.Float(string='% descuento aplicado', digits=(5, 2), readonly=True)
    descuento_origen = fields.Char(string='Descuento', readonly=True)
    precio_desglose = fields.Json(string='Desglose del precio', readonly=True)
    precio_desglose_html = fields.Html(string='Cómo se calculó el precio',
                                       compute='_compute_precio_desglose_html', sanitize=False)
    # 20-nov (Safra): el cálculo con que se guardó la persiana; al editar la
    # cotización, el portal marca los precios que cambiaron desde entonces.
    precio_calculo = fields.Json(string='Cálculo guardado', readonly=True, copy=False)
    # 04-dic (Safra): cuando el portal actualiza solo los precios al abrir la
    # cotización (R-070), aquí queda el cálculo que guardó el cliente; el
    # portal sigue marcando en azul lo que cambió desde entonces hasta que el
    # cliente vuelva a guardar.
    precio_calculo_cliente = fields.Json(string='Cálculo que guardó el cliente', readonly=True, copy=False)

    @api.depends('precio_desglose', 'price_unit')
    def _compute_precio_desglose_html(self):
        for line in self:
            line.precio_desglose_html = self._tabla_desglose(line.precio_desglose or [], line.price_unit)

    @api.model
    def _tabla_desglose(self, conceptos, total):
        if not conceptos:
            return False
        filas = Markup('').join(
            Markup('<tr><td>%s</td><td class="text-muted">%s</td><td class="text-end">%s</td></tr>') % (
                c['concepto'], c['calculo'], pesos(c['valor'])) for c in conceptos)
        return Markup(
            '<table class="table table-sm mb-0"><thead><tr><th>Concepto</th><th>Cálculo</th>'
            '<th class="text-end">Valor</th></tr></thead><tbody>%s</tbody><tfoot><tr><th colspan="2">'
            'Precio unitario</th><th class="text-end">%s</th></tr></tfoot></table>') % (filas, pesos(total))

    # ------------------------------------------------------------------
    # Motor de cálculo
    # ------------------------------------------------------------------

    def _contexto_precio(self, pedido, precio_tela, cantidad_cobrada):
        """Variables de las condiciones y cantidades de precio: las mismas de
        Validaciones (campos del formulario por su código, ancho, alto,
        con_motor…) más las del precio."""
        self.ensure_one()
        ctx = self._contexto_reglas(1, [], pedido or {}, para_precio=True)
        ctx.update(variables_precio(precio_tela, cantidad_cobrada, (self.width or 0.0) * (self.height or 0.0),
                                    self._saltos_unificacion()))
        return ctx

    def _saltos_unificacion(self):
        """Reunión 13-nov: saltos de tubo entre el que la persiana necesita
        (por ancho y alto) y el de la Unificación de mando (R8 → R16 uno,
        R8 → R24 dos). 0 sin unificación o sin tabla de estructura."""
        self.ensure_one()
        attrs = self.attribute_values or {}
        unificacion, system = attrs.get('unificacion_mando'), self.system_id
        if not unificacion or not system:
            return 0
        Rule = self.env['safra.structure.rule'].sudo()
        if not Rule.search_count([('system_ids', 'in', system.id)]):
            return 0
        motorizada = bool(self.has_motor or attrs.get('unificacion_motor'))
        try:
            parametros = dict(motorized=motorizada, cabezal=self._cabezal_elegido()[0],
                              **self._params_estructura())
            sin = Rule.elegir(system, self.width or 0.0, self.height or 0.0, unificacion=None,
                              **parametros)['regla']
            con = Rule.elegir(system, self.width or 0.0, self.height or 0.0, unificacion=unificacion,
                              **parametros)['regla']
        except Exception:  # noqa: BLE001 — sin datos de estructura no hay saltos que cobrar
            return 0
        if not (sin and con):
            return 0
        # Se cuentan los tubos del mismo accionamiento (R8 → R16 → R24 en la
        # manual); si alguno no está en esa tabla, la secuencia mixta.
        for tubos in (Rule.tubos_ordenados(system, motorized=motorizada), Rule.tubos_secuencia(system)):
            if sin.tubo in tubos and con.tubo in tubos:
                return max(0, tubos.index(con.tubo) - tubos.index(sin.tubo))
        return 0

    @api.model
    def _contexto_ejemplo_precio(self):
        """Contexto de una persiana vacía para revisar al guardar que las
        fórmulas de precio solo usen variables que existen."""
        ctx = self._contexto_ejemplo()
        ctx.update(variables_precio(0.0, 0.0, 0.0))
        return ctx

    def _evaluar_precio(self, codigo, ctx, que, avisos):
        try:
            return evaluar_formula(codigo, ctx)[0]
        except Exception as e:  # noqa: BLE001 — una fórmula de Safra mal escrita no rompe el portal
            avisos.append('No se pudo calcular %s: %s' % (que, str(e.args[0] if e.args else e)
                                                           .split(' while evaluating')[0]))
            return None

    def _opciones_cobradas(self, system, fecha, ctx, avisos, sin_tela=False):
        """[(línea de variable, cantidad)] que cobra la persiana: las
        opciones elegidas (una por variable y campo) que cumplen su
        condición, y las variables del sistema que la cumplen.
        Hallazgo R-090: en un sistema que se cobra solo con sus opciones
        (`sin_tela`), la opción que se cobra en la misma unidad del sistema
        toma la cantidad cobrada del sistema, con su Cobro mínimo."""
        Linea = self.env['safra.precio.variable.linea']
        campos = ctx.get('atributos') or {}
        res, tomadas = [], set()
        # 20-nov (Safra): primero las filas del sistema y luego las de todos
        # los sistemas; si una línea tiene fila por ítem y por etiqueta, cobra
        # la del tipo que dice la variable («Precio por»).
        vigentes = Linea._vigentes(system, fecha).sorted(lambda l: (
            not l.system_id,
            (l.opcion_valor or '').startswith(ETIQUETA) != (l.variable_id.agrupar == 'etiqueta')))
        for linea in vigentes:
            clave = (linea.variable_id.id, linea.field_id.id)
            if linea.field_id and clave in tomadas:
                continue
            if not linea._elegida(campos, system):
                continue
            if linea.condicion and not self._evaluar_precio(
                    linea.condicion, ctx, 'la condición de %s' % linea._nombre(), avisos):
                continue
            if linea.field_id:
                tomadas.add(clave)
            forma = linea.variable_id.forma_cobro
            formula = linea.formula_cantidad or linea.variable_id.formula_cantidad
            if forma in FORMAS_PCT:
                cantidad = 1.0
            elif formula:
                cantidad = self._evaluar_precio(formula, ctx, 'la cantidad de %s' % linea._nombre(), avisos)
                if cantidad is None:
                    continue
            elif sin_tela and forma == (system.unidad_cobro or 'm2'):
                cantidad = system._cantidad_cobrada(self.width, self.height)
            elif forma == 'ml_ancho':
                cantidad = self.width or 0.0
            elif forma == 'ml_alto':
                cantidad = self.height or 0.0
            elif forma in ('m2', 'm2_tela'):
                cantidad = ctx['area']
            else:  # unidad; m2_base va por la cantidad cobrada
                cantidad = 1.0
            res.append((linea, float(cantidad or 0.0)))
        return res

    def _descuento_motor_alineado(self, pedido):
        """Tarea 13416, punto 6: % que se suma al descuento del motor desde
        la segunda persiana alineada con motor en la misma localización
        (Ajustes; 0 = no aplica). Las persianas anteriores llegan del portal
        en `pedido['lineas_previas']` o salen de la cotización."""
        self.ensure_one()
        pct = self._parametro('safra.motor_alineado_pct', 0.0)
        if not pct or not self.aligned or not self._con_motor():
            return 0.0
        previas = (pedido or {}).get('lineas_previas')
        if previas is None:
            previas = self._lineas_previas()
        lugar = normalizar(self.location)
        return pct if any(p.get('alineado') and p.get('con_motor') and normalizar(p.get('localizacion')) == lugar
                          for p in previas) else 0.0

    def _lineas_previas(self):
        """Las persianas de la cotización que van antes de esta."""
        self.ensure_one()
        res = []
        for line in self.quote_id.line_ids:
            if line == self:
                break
            res.append({'alineado': bool(line.aligned), 'localizacion': line.location or '',
                        'con_motor': line._con_motor()})
        return res

    def _descuento_persiana(self, system, fila, fecha, partner):
        """(%, origen) del descuento de la tela de `fila` (sin exhibición):
        el mayor entre la lista del cliente, la promoción del mes y el fin de
        colección."""
        self.ensure_one()
        telas = [(f, c) for f, c in self._telas_precio() if f]
        indice, color = next(((i, c) for i, (f, c) in enumerate(telas)
                              if f == fila.fabric_id and (not fila.color_id or c == fila.color_id)), (None, None))
        Descuento = self.env['safra.precio.descuento']
        res = Descuento._elegir(partner, system, fila.fabric_id, fecha, color=color, telas=telas)
        # Safra (1-dic): en los 2 en 1, la tela sin descuento en el sistema
        # toma el del sistema de su subsistema (como el precio).
        otro = system._sistema_de_tela(indice) if not res[0] else None
        if otro:
            del_otro = Descuento._elegir(partner, otro, fila.fabric_id, fecha, color=color, telas=telas)
            if del_otro[0]:
                res = del_otro
        return res

    def _partner_precio(self, partner=None):
        self.ensure_one()
        return partner or self.quote_id.partner_id or self.env.user.partner_id

    def _descuento_tela_actual(self, partner=None):
        """% de descuento que ya tiene la tela principal de la persiana, sin
        exhibición (reglas de exhibición: el adicional no puede pasar del
        tope sumado a este)."""
        self.ensure_one()
        system = self.system_id.sudo()
        if not system:
            return 0.0
        fecha = (self.quote_id.date if self.quote_id else None) or self.env['safra.quote']._hoy_colombia()
        base = self.env['safra.precio.base'].sudo().calcular(
            system, self.width, self.height, self._telas_precio(), fecha=fecha)
        tramos = base.get('tramos') or []
        if base['faltan'] or not tramos:
            return 0.0
        return self._descuento_persiana(system, tramos[0][0], fecha, self._partner_precio(partner))[0]

    def _linea_motor(self, system=None, fecha=None):
        """La opción del motor elegido en Variables por sistema (o vacío)."""
        self.ensure_one()
        system = system or self.system_id.sudo()
        if not system or not self.motor:
            return self.env['safra.precio.variable.linea']
        fecha = fecha or (self.quote_id.date if self.quote_id else None) or self.env['safra.quote']._hoy_colombia()
        return self.env['safra.precio.variable.linea']._vigentes(system, fecha).filtered(
            lambda l: l.variable_id.code == 'motor' and (l.opcion_valor or '').strip() == str(self.motor).strip())[:1]

    def _tope_motor_exhibicion(self):
        """Reunión 13-nov: el tope adicional del motor en exhibición es el
        de su opción en Variables por sistema; si no lo tiene, el de Ajustes."""
        self.ensure_one()
        tope = self._linea_motor().exhibicion_max
        if tope is False or tope is None:
            return self._parametro('safra.exhibicion.motor_adicional_max', 15)
        return tope

    def _descuento_motor_sin_control(self, ctx, linea=None):
        """Portal actual de Safra: el motor de una persiana que no requiere
        control baja de precio (hallazgo R-077: solo con la opción de control
        marcada «Descuento motor sin control» en Referencias).
        Reunión 20-nov (ajuste 4): lo dice la opción del motor en Variables
        por sistema (`linea`: así solo lo tienen unos motores y sistemas, p. ej.
        el Wifi del Enrollable), como % de descuento o como valor; si la opción
        no lo tiene, el % de Ajustes (0 = no aplica). Devuelve (tipo, monto):
        ('pct', 5) o ('valor', 70000); monto 0 si no aplica."""
        propio = linea.descuento_sin_control if linea else None
        if propio is None or propio is False:
            tipo, monto = 'pct', self._parametro('safra.motor_sin_control_pct', 0.0)
        else:
            tipo, monto = linea.sin_control_tipo or 'pct', propio
        if not monto or 'control' not in (ctx.get('campos') or ()):
            return tipo, 0.0
        control = (ctx.get('atributos') or {}).get('control')
        if hasattr(control, 'id'):
            control = control.id
        control = str(control or '').strip()
        # Hallazgo R-077 (Safra): solo la opción de control marcada «Descuento
        # motor sin control» en Referencias (p. ej. «No Requiero Control»); ni
        # Control vacío ni «Sin control (canal de otra persiana)».
        if control.lower() in ('', 'sin', 'false', 'none'):
            return tipo, 0.0
        if control == '0':
            lineas = self._linea_control_sin_producto((ctx.get('atributos') or {}).get('motor'))
        else:
            campo = self.env['safra.field'].sudo().search([('code', '=', 'control')], limit=1)
            lineas = self._lineas_opcion(campo, control) if campo else self.env['safra.fabric.color']
        return tipo, (monto if lineas.filtered('con_descuento_sin_control') else 0.0)

    def _linea_control_sin_producto(self, motor):
        """El portal manda '0' por la línea sin producto de la referencia de
        controles que ofrece para el motor y el sistema (p. ej. «No Requiero
        Control»); sin esa línea, '0' es «Sin control (canal de otra
        persiana)». Devuelve esa línea o vacío."""
        Color = self.env['safra.fabric.color'].sudo()
        if hasattr(motor, 'id'):
            motor = motor.id
        motor = str(motor or '').strip()
        if not motor or motor in ('0', 'sin'):
            return Color
        linea = Color._linea_desde_valor(motor)
        if not linea and motor.isdigit():
            linea = Color.browse(int(motor)).exists()
        producto = linea.product_tmpl_id if linea else None
        if not producto:
            return Color
        lineas = Color._lineas_control(producto, self.system_id)
        return (lineas or Color).filtered(lambda l: not l.product_tmpl_id)[:1]

    def _precio_calculo(self, pedido=None, partner=None):
        """Precio unitario de la persiana con su desglose por conceptos:
        {precio, precio_lista, descuento, descuento_origen, conceptos,
        analisis, faltan, detalle, avisos}. `analisis`: por concepto, el
        valor antes y después de su descuento (informe Descuentos por
        pedido)."""
        self.ensure_one()
        res = {'precio': 0, 'precio_lista': 0, 'descuento': 0.0, 'descuento_origen': '',
               'conceptos': [], 'analisis': [], 'faltan': [], 'detalle': '', 'vigencia': '', 'avisos': [],
               'campos_precio': [], 'tela_lista': 0, 'tela_neto': 0, 'tela_pct': 0.0, 'por_campo': {}, 'sin_campo': []}
        system = self.system_id.sudo()
        if not system:
            return res
        Quote = self.env['safra.quote']
        fecha = (self.env.context.get('safra_fecha_precio')
                 or (self.quote_id.date if self.quote_id else None) or Quote._hoy_colombia())
        base = self.env['safra.precio.base'].sudo().calcular(
            system, self.width, self.height, self._telas_precio(), fecha=fecha)
        res.update(detalle=base['detalle'], faltan=base['faltan'], vigencia=base.get('vigencia') or '')
        fila = base.get('fila')
        if base['faltan'] or not (fila or base.get('sin_tela')):
            # Safra (1-dic): la tela sin precio (o en 0) muestra $0 junto a
            # su campo, en vez de nada.
            sin_precio = base.get('faltan_telas') or []
            res['campos_precio'] = [code for code in ['fabric_id'] + ['fabric_id_%d' % n for n in range(2, 6)]
                                    if self[code] and self[code].id in sin_precio]
            return res
        if pedido is None:
            pedido = self.quote_id._datos_pedido() if self.quote_id else {}
        partner = self._partner_precio(partner)
        cantidad = base['cantidad']
        # Sin precio de tela (R-064, R-068): no hay tramos de tela.
        tramos = [] if base.get('sin_tela') else (base.get('tramos') or [(fila, cantidad)])
        # La tela principal es la primera con precio (en un 2 en 1 la primera
        # puede no tenerlo y cobrarse en 0).
        principal = next((f for f, _q in tramos if f.precio), tramos[0][0]) if tramos else fila
        unitario = principal.precio or 0.0
        ctx = self._contexto_precio(pedido, unitario, cantidad)
        avisos = res['avisos']
        opciones = self._opciones_cobradas(system, fecha, ctx, avisos, sin_tela=base.get('sin_tela'))
        # 13-nov (Safra): como el portal actual, cada campo que cobra muestra
        # su valor; estos son los campos con precio en el sistema.
        res['campos_precio'] = sorted(set(
            self.env['safra.precio.variable.linea']._vigentes(system, fecha).filtered(
                lambda l: l.variable_id.forma_cobro != 'pct_base').mapped('field_id.code')))
        simbolo = {'m2': 'm²', 'ml_ancho': 'ml', 'ml_alto': 'ml'}.get(system.unidad_cobro or 'm2', 'und')
        conceptos, analisis = res['conceptos'], res['analisis']

        def agregar(grupo, concepto, calculo, valor, linea=None, lista=None, nota=''):
            if valor:
                conceptos.append({'grupo': grupo, 'concepto': concepto, 'calculo': calculo,
                                  'valor': round(valor, 2),
                                  # El precio sin descuento, para tacharlo.
                                  'lista': round(valor if lista is None else lista, 2),
                                  'variable': linea.variable_id.code if linea else '',
                                  'campo': linea.field_id.code or '' if linea else '',
                                  'nota': nota})
            return valor

        def analizar(grupo, concepto, bruto, pct=0.0, origen='', linea=None, neto=None):
            if bruto or neto:
                neto = bruto * (1 - pct / 100) if neto is None else neto
                analisis.append({'grupo': grupo, 'concepto': concepto, 'variable':
                                 linea.variable_id.code if linea else '', 'bruto': round(bruto, 2),
                                 'descuento_pct': round(pct, 2), 'descuento': round(bruto - neto, 2),
                                 'neto': round(neto, 2), 'origen': origen or ''})

        def de_forma(*formas):
            return [(l, q) for l, q in opciones if l.variable_id.forma_cobro in formas]

        def nombre_tela(f):
            return ' '.join(p for p in (f.fabric_id.name, f.color_id.name) if p) or system.name

        def tela_y_sistema(f):
            """Safra (1-dic): en los 2 en 1, de qué sistema es el precio de la
            tela: «Blackout Ebano (ENROLLABLE)» o el del propio 2 en 1."""
            if system.cobro_telas == 'suma' or (f.system_id and f.system_id != system):
                return '%s (%s)' % (nombre_tela(f), f.system_id.name or system.name)
            return nombre_tela(f)

        # 2. Descuento de cada tela (uno solo: el mayor, sin sumar; reunión
        # 13-nov) y, en exhibición, el adicional del asesor sumado a él.
        exhibicion = (self.exhibicion_descuento or 0.0) if self.exhibition else 0.0
        descuentos = {}
        for f, _q in tramos:
            if f.id not in descuentos:
                pct_f, origen_f = self._descuento_persiana(system, f, fecha, partner)
                if exhibicion:
                    origen_f = ('%s + %s de exhibición' % (origen_f, porcentaje(exhibicion))
                                if pct_f else 'de exhibición')
                    pct_f = min(pct_f + exhibicion, 100.0)
                descuentos[f.id] = (pct_f, origen_f)
        pct, origen = descuentos.get(principal.id, (0.0, ''))

        # 1. Precio de lista (cada tela que se cobra + recargos por m² y % sobre la base).
        lista_tela = 0.0
        for f, q in tramos:
            monto = q * f.precio
            lista_tela += monto
            if len(tramos) == 1:
                nombre = base['tela'] or system.name
                if f.system_id and f.system_id != system:
                    nombre = '%s (%s)' % (nombre, f.system_id.name)
                agregar('base', 'Precio de lista · %s' % nombre,
                        '%s %s × %s · lista %s' % (numero(q), simbolo, pesos(f.precio), base['vigencia']), monto)
            else:
                agregar('base', 'Precio de lista · %s' % tela_y_sistema(f),
                        '%s %s × %s · lista %s' % (numero(q), simbolo, pesos(f.precio), base['vigencia']), monto)
            analizar('base', 'Tela · %s' % nombre_tela(f), monto, *descuentos[f.id])
        lista = lista_tela
        extras = 0.0
        for linea, _q in de_forma('m2_base'):
            valor = agregar('base', linea._nombre(), '%s %s × %s' % (
                numero(cantidad), simbolo, pesos(linea.valor)), cantidad * (linea.valor or 0.0), linea)
            extras += valor
            analizar('base', linea._nombre(), valor, pct, origen, linea)
        for linea, _q in de_forma('pct_base'):
            valor = agregar('base', linea._nombre(), '%s de %s' % (
                porcentaje(linea.valor), pesos(lista_tela)), lista_tela * (linea.valor or 0.0) / 100, linea)
            extras += valor
            analizar('base', linea._nombre(), valor, pct, origen, linea)
        lista += extras
        if len(tramos) == 1:
            descuento_total = lista * pct / 100
            if pct:
                agregar('descuento', 'Descuento %s' % origen, '%s de %s' % (
                    porcentaje(pct), pesos(lista)), -descuento_total)
        else:
            # 2 en 1: cada tela con su descuento; lo que se suma a la lista
            # (perfil…) lleva el de la tela principal.
            descuento_total = 0.0
            for f, q in tramos:
                pct_f, origen_f = descuentos[f.id]
                if pct_f:
                    monto = q * f.precio
                    descuento_total += agregar('descuento', 'Descuento %s · %s' % (origen_f, tela_y_sistema(f)),
                                               '%s de %s' % (porcentaje(pct_f), pesos(monto)),
                                               -monto * pct_f / 100)
            if pct and extras:
                descuento_total += agregar('descuento', 'Descuento %s · adicionales de la lista' % origen,
                                           '%s de %s' % (porcentaje(pct), pesos(extras)), -extras * pct / 100)
            descuento_total = -descuento_total or 0.0
        persiana = lista - descuento_total
        pct_efectivo = round(descuento_total / lista * 100, 2) if lista else 0.0
        origenes = []
        for _pct, o in descuentos.values():
            if o and o not in origenes:
                origenes.append(o)
        res.update(descuento=pct if len(tramos) == 1 else pct_efectivo, descuento_origen=', '.join(origenes))
        # 3. Bolsillo y lo que se cobra a la tela con descuento.
        tela_desc = unitario * (1 - pct / 100)
        tela = 0.0
        for linea, q in de_forma('m2_tela'):
            tela += agregar('tela', linea._nombre(), '%s m² × %s (tela con descuento)' % (
                numero(q, 3), pesos(tela_desc)), q * tela_desc, linea)
            analizar('tela', linea._nombre(), q * unitario, pct, origen, linea)
        # 5. Adicionales con su propio descuento: el de la opción o el del
        # mes, del cliente o de fin de colección del accesorio (el mayor). El
        # motor suma los de exhibición, persiana alineada y sin control.
        motor_extra = self.exhibicion_descuento_motor if self.exhibition else 0.0
        alineado = self._descuento_motor_alineado(pedido)
        # Tarea 10524 (R-065): los textos de la nota del motor, de Ajustes.
        Param = self.env['ir.config_parameter'].sudo()
        txt_prefijo, txt_exhibicion, txt_alineado, txt_sin_control = (
            (Param.get_param('safra.motor_nota.%s' % clave) or '').strip() or defecto
            for clave, defecto in (('prefijo', 'Incluye'), ('exhibicion', 'de exhibición'),
                                   ('alineado', 'por persiana alineada'), ('sin_control', 'sin control')))
        Descuento = self.env['safra.precio.descuento']
        adicionales, motores = 0.0, 0.0
        for linea, q in de_forma('unidad', 'ml_ancho', 'ml_alto', 'm2'):
            desc, origen_acc = Descuento._elegir_accesorio(partner, system, linea, fecha)
            extras_motor = []
            tipo_sin, monto_sin = self._descuento_motor_sin_control(ctx, linea) \
                if linea.variable_id.code == 'motor' else ('pct', 0.0)
            pct_sin_control = monto_sin if tipo_sin == 'pct' else 0.0
            resta_sin = q * monto_sin if tipo_sin == 'valor' else 0.0
            # Hallazgo R-065 (Safra): los % de persiana alineada y sin control
            # van en cascada, sobre el motor ya con su descuento (el del
            # modelo o del mes, más el adicional de exhibición sumado a él).
            cascada = []
            if linea.variable_id.code == 'motor':
                for valor_extra, texto in ((motor_extra, txt_exhibicion), (alineado, txt_alineado),
                                           (pct_sin_control, txt_sin_control)):
                    if valor_extra:
                        extras_motor.append('%s %s' % (porcentaje(valor_extra), texto))
                desc = min(desc + motor_extra, 100.0)
                cascada = [(c, t) for c, t in ((alineado, txt_alineado), (pct_sin_control, txt_sin_control))
                           if c]
            factor = 1 - desc / 100
            for c, _t in cascada:
                factor *= 1 - min(c, 100.0) / 100
            bruto = q * (linea.valor or 0.0)
            calculo = '%s × %s' % (numero(q), pesos(linea.valor)) if q != 1 else pesos(linea.valor)
            if resta_sin:
                # Ajuste 4: el valor sin control baja el precio del motor
                # antes de sus descuentos.
                resta_sin = min(resta_sin, bruto)
                bruto -= resta_sin
                calculo = '(%s − %s %s)' % (calculo, pesos(resta_sin), txt_sin_control)
                extras_motor.append('%s %s' % (pesos(resta_sin), txt_sin_control))
            saltos = ctx.get('saltos_unificacion') or 0
            if linea.field_id.code in CAMPOS_CUALQUIER_VALOR and saltos and \
                    abs(q - saltos * (self.width or 0.0)) < 1e-6:
                calculo = '%d %s × %s m × %s' % (saltos, 'salto' if saltos == 1 else 'saltos',
                                                 numero(self.width), pesos(linea.valor))
            if desc:
                calculo += ' − %s' % porcentaje(desc)
                if origen_acc and origen_acc != 'de la opción':
                    calculo += ' (descuento %s)' % origen_acc
                if linea.variable_id.code == 'motor' and motor_extra:
                    calculo += ' (con %s %s)' % (porcentaje(motor_extra), txt_exhibicion)
            for c, texto in cascada:
                calculo += ' − %s %s' % (porcentaje(c), texto)
            neto = bruto * factor
            # Hallazgo R-085 (Safra): junto al campo Motor se ve por qué baja
            # (persiana alineada, exhibición, sin control), no solo el valor.
            nota = ', '.join(extras_motor)
            valor = agregar('adicional', linea._nombre(), calculo, neto, linea, lista=bruto + resta_sin,
                            nota=nota and '%s %s' % (txt_prefijo, nota))
            # En el informe de descuentos, el valor sin control también es
            # descuento: el bruto es el precio del motor completo.
            analizar('adicional', linea._nombre(), bruto + resta_sin, round((1 - factor) * 100, 4),
                     ' + '.join(p for p in [origen_acc] + extras_motor if p), linea, neto=neto)
            adicionales += valor
            if linea.variable_id.code == 'motor':
                motores += valor
        # 4. Recargos % sobre la persiana con descuento (y el bolsillo) y
        # sobre el motor.
        recargos = 0.0
        for linea, _q in de_forma('pct_persiana'):
            valor = agregar('recargo', linea._nombre(), '%s de %s' % (
                porcentaje(linea.valor), pesos(persiana + tela)),
                (persiana + tela) * (linea.valor or 0.0) / 100, linea)
            recargos += valor
            analizar('recargo', linea._nombre(), valor, linea=linea)
        for linea, _q in de_forma('pct_motor'):
            valor = agregar('recargo', linea._nombre(), '%s de %s' % (
                porcentaje(linea.valor), pesos(motores)), motores * (linea.valor or 0.0) / 100, linea)
            recargos += valor
            analizar('recargo', linea._nombre(), valor, linea=linea)
        total = persiana + tela + recargos + adicionales
        # 6. Safra Express (sprint 1.6): % sobre el total de la persiana.
        factor = 1.0
        sin_descuento = total + descuento_total
        # El portal suma Safra Express aparte: el cálculo guardado lleva
        # también el precio sin él (para compararlo al editar).
        res['precio_sin_express'] = redondear(total)
        if pedido.get('safra_express'):
            express = self._parametro('safra.express_pct', 15)
            factor += express / 100
            valor = agregar('express', 'Safra Express', '%s de %s' % (
                porcentaje(express), pesos(total)), total * express / 100)
            total += valor
            analizar('express', 'Safra Express', valor)
        # El desglose sigue el orden de la fórmula (los adicionales se
        # calculan antes que el recargo sobre el motor, pero van después).
        conceptos.sort(key=lambda c: ORDEN_GRUPOS.index(c['grupo']))
        res['precio'] = redondear(total)
        self._precio_por_campo(res, tramos, descuentos, pct, simbolo, base)
        res['precio_lista'] = redondear(sin_descuento * factor) if descuento_total else res['precio']
        return res

    def _guardar_calculo_cliente(self):
        """Antes de que el portal actualice solo el precio (R-070): guarda
        el cálculo que dejó el cliente, si no hay uno ya. Las persianas sin
        cálculo guardado (antes del 20-nov) guardan solo el total."""
        for line in self.filtered(lambda l: not l.precio_calculo_cliente):
            if line.precio_calculo:
                line.precio_calculo_cliente = line.precio_calculo
                continue
            total = line.price_unit or 0.0
            if line.quote_id.safra_express:
                total = total / (1 + line._parametro('safra.express_pct', 15) / 100)
            line.precio_calculo_cliente = {'solo_total': True, 'precio': total}

    def _cambios_desde_guardado(self, calculo):
        """20-nov (Safra): lo que cambió del precio de la persiana guardada
        (`calculo`: el de hoy, como lo pide el portal, sin Safra Express):
        {'por_campo': {campo: valor guardado}, 'sin_campo': {concepto: valor
        guardado}, 'precio': total guardado o None}. Las persianas guardadas
        antes del 20-nov solo comparan el total."""
        self.ensure_one()
        # Si el portal ya actualizó solo el precio (R-070), se compara con lo
        # que guardó el cliente.
        guardado = self.precio_calculo_cliente or self.precio_calculo or {}
        res = {'por_campo': {}, 'sin_campo': {}, 'precio': None}
        if guardado.get('solo_total'):
            total = guardado.get('precio') or 0.0
        elif guardado:
            antes = {k: v.get('valor') or 0 for k, v in (guardado.get('por_campo') or {}).items()}
            ahora = {k: v.get('valor') or 0 for k, v in (calculo.get('por_campo') or {}).items()}
            res['por_campo'] = {k: antes.get(k, 0) for k in set(antes) | set(ahora)
                                if redondear(antes.get(k, 0)) != redondear(ahora.get(k, 0))}
            antes = {c['concepto']: c['valor'] for c in guardado.get('sin_campo') or []}
            ahora = {c['concepto']: c['valor'] for c in calculo.get('sin_campo') or []}
            res['sin_campo'] = {k: antes.get(k, 0) for k in set(antes) | set(ahora)
                                if redondear(antes.get(k, 0)) != redondear(ahora.get(k, 0))}
            total = guardado.get('precio_sin_express', guardado.get('precio') or 0)
        else:
            total = self.price_unit or 0.0
            if self.quote_id.safra_express:
                total = total / (1 + self._parametro('safra.express_pct', 15) / 100)
        if redondear(total) != redondear(calculo.get('precio') or 0):
            res['precio'] = redondear(total)
        return res

    @api.model
    def _variables_sobre_tela(self):
        """Códigos de las variables que se ven sumadas a la tela en el portal
        (reunión 20-nov, ajuste 10): las de «% sobre el precio base»."""
        return set(self.env['safra.precio.variable'].sudo().with_context(active_test=False).search(
            [('forma_cobro', '=', 'pct_base')]).mapped('code'))

    def _precio_por_campo(self, res, tramos, descuentos, pct, simbolo, base):
        """19-nov (Safra): cada cálculo junto a su campo en el portal, con
        su descuento. La tela va en Referencia (en el 2 en 1, cada tela en
        su espacio); lo que se suma al precio de lista (perfil, profundidad)
        lleva el descuento de la tela; los adicionales ya lo traen. También
        el precio de lista de la tela y la tela con descuento, para el
        encabezado del precio."""
        espacios = [('fabric_id', self.fabric_id)] + [
            ('fabric_id_%d' % n, self['fabric_id_%d' % n]) for n in range(2, 6)]
        usados = set()

        def campo_tela(fabric):
            if len(tramos) > 1:
                for code, tela in espacios:
                    if code not in usados and tela == fabric:
                        usados.add(code)
                        return code
            return 'fabric_id'

        por_campo = {}

        def sumar(campo, valor, calculo, lista=None, variable='', nota=''):
            dato = por_campo.setdefault(campo, {'valor': 0.0, 'calculo': [], 'lista': 0.0, 'variables': set(),
                                                'notas': []})
            if nota:
                dato['notas'].append(nota)
            dato['valor'] += valor
            dato['lista'] += valor if lista is None else lista
            if variable:
                dato['variables'].add(variable)
            if calculo:
                dato['calculo'].append(calculo)

        lista = neto = 0.0
        for f, q in tramos:
            pct_f = descuentos[f.id][0]
            monto = q * f.precio
            lista += monto
            neto += monto * (1 - pct_f / 100)
            calculo = '%s %s × %s' % (numero(q), simbolo, pesos(f.precio))
            if len(tramos) == 1 and f.fabric2_id:
                calculo += ' (%s)' % f._nombre_telas()
            elif len(tramos) == 1 and base.get('tela') and (f.fabric_id != self.fabric_id):
                calculo += ' (%s)' % f.fabric_id.name
            if pct_f:
                calculo += ' − %s' % porcentaje(pct_f)
            sumar(campo_tela(f.fabric_id), monto * (1 - pct_f / 100), calculo, lista=monto)
        sin_campo = []
        sobre_tela = self._variables_sobre_tela()
        for c in res['conceptos']:
            # La tela, su descuento y Safra Express van en el encabezado y el
            # total; lo demás, junto a su campo o, si no tiene (recargo por
            # tubo, motor ensamblado…), en su propio renglón.
            if c['grupo'] in ('descuento', 'express') or not c.get('variable'):
                continue
            valor, calculo = c['valor'], c['calculo']
            if c['grupo'] == 'base' and pct:
                valor = valor * (1 - pct / 100)
                calculo = '%s − %s' % (calculo, porcentaje(pct))
            if c['grupo'] == 'base' and c['variable'] in sobre_tela:
                # Reunión 20-nov (ajuste 10): el % sobre el precio base
                # (profundidad de onda, vertical irregular) no va junto a su
                # campo: se ve sumado al precio de la tela.
                lista += c['valor']
                neto += valor
                sumar('fabric_id', valor, '%s (%s)' % (calculo, c['concepto']), lista=c['valor'])
                if res.get('detalle'):
                    res['detalle'] = '%s + %s: %s' % (res['detalle'], c['concepto'], c['calculo'])
                continue
            if c.get('campo'):
                # Con su precio sin descuento (se tacha en el portal).
                sumar(c['campo'], valor, calculo, lista=c['valor'] if c['grupo'] == 'base' else c.get('lista', valor),
                      variable=c.get('variable') or '', nota=c.get('nota') or '')
            else:
                sin_campo.append({'concepto': c['concepto'], 'calculo': calculo, 'valor': round(valor, 2)})
        res['sin_campo'] = sin_campo
        res['por_campo'] = {k: {'valor': round(v['valor'], 2), 'lista': round(v['lista'], 2),
                                'calculo': ' + '.join(v['calculo']), 'variables': sorted(v['variables']),
                                'nota': ' · '.join(v['notas'])}
                            for k, v in por_campo.items()}
        res['tela_lista'] = redondear(lista)
        res['tela_neto'] = redondear(neto)
        res['tela_pct'] = round((1 - neto / lista) * 100, 2) if lista else 0.0

    def _guardar_precio_base(self):
        """Al guardar desde el portal o el cargue masivo: precio unitario con
        la lista vigente, las variables, el descuento y Safra Express, su
        desglose y los conceptos del informe Descuentos por pedido."""
        Concepto = self.env['safra.precio.concepto'].sudo()
        for line in self:
            calculo = line._precio_calculo()
            line.write({
                'precio_calculo': calculo,
                'price_unit': calculo['precio'],
                'precio_lista': calculo['precio_lista'],
                'descuento_pct': calculo['descuento'],
                'descuento_origen': calculo['descuento_origen'] or False,
                'precio_detalle': calculo['detalle'] or False,
                'precio_desglose': calculo['conceptos'] or False,
            })
            Concepto.search([('line_id', '=', line.id)]).unlink()
            cantidad = line.quantity or 1
            Concepto.create([{
                'line_id': line.id, 'grupo': a['grupo'], 'concepto': a['concepto'],
                'variable': a['variable'] or False, 'origen': a['origen'] or False,
                'descuento_pct': a['descuento_pct'], 'cantidad': cantidad,
                'bruto': a['bruto'] * cantidad, 'descuento': a['descuento'] * cantidad,
                'neto': a['neto'] * cantidad,
            } for a in calculo['analisis']])


class SafraPrecioConcepto(models.Model):
    """Reunión 13-nov (tarea 13416, punto 3): por pedido, qué se cobró de
    cada concepto (tela, perfil, motor…), qué descuento llevó y de dónde
    salió, para ver en qué insumo se dio cada descuento. Se rehace al
    guardar la persiana."""
    _name = 'safra.precio.concepto'
    _description = 'Concepto del precio de una persiana (descuentos por pedido)'
    _order = 'quote_id desc, line_id, id'

    line_id = fields.Many2one('safra.quote.line', string='Persiana', required=True,
                              ondelete='cascade', index=True)
    quote_id = fields.Many2one(related='line_id.quote_id', store=True, string='Cotización', index=True)
    partner_id = fields.Many2one(related='line_id.quote_id.partner_id', store=True, string='Cliente')
    asesor_id = fields.Many2one(related='line_id.quote_id.user_id', store=True, string='Asesor')
    fecha = fields.Date(related='line_id.quote_id.date', store=True, string='Fecha')
    system_id = fields.Many2one(related='line_id.system_id', store=True, string='Sistema')
    grupo = fields.Selection([
        ('base', 'Tela y precio de lista'), ('tela', 'Bolsillo'), ('adicional', 'Adicional'),
        ('recargo', 'Recargo'), ('express', 'Safra Express')], string='Grupo')
    concepto = fields.Char(string='Concepto')
    variable = fields.Char(string='Variable')
    origen = fields.Char(string='Descuento aplicado')
    cantidad = fields.Float(string='Cantidad de persianas', aggregator=False)
    descuento_pct = fields.Float(string='% descuento', digits=(5, 2), aggregator='avg')
    bruto = fields.Float(string='Antes del descuento', digits=(12, 0))
    descuento = fields.Float(string='Valor del descuento', digits=(12, 0))
    neto = fields.Float(string='Cobrado', digits=(12, 0))


class SafraQuoteAprobacion(models.Model):
    """Matriz, fila 3 (guía 2.3): el descuento de exhibición necesita la
    aprobación de Gerencia comercial antes de confirmar la venta. Si la
    rechaza, el asesor sigue trabajando la cotización y al guardarla se
    pide otra vez."""
    _inherit = 'safra.quote'

    aprobacion_comercial = fields.Selection(
        [('pendiente', 'Pendiente'), ('aprobada', 'Aprobada'), ('rechazada', 'Rechazada')],
        string='Aprobación comercial', copy=False, readonly=True, tracking=True)
    aprobacion_comercial_resumen = fields.Text(
        string='Descuentos de exhibición', copy=False, readonly=True,
        help='Los descuentos que se pidieron (o aprobaron). Si el asesor los cambia, se pide la '
             'aprobación otra vez.')
    aprobacion_comercial_motivo = fields.Text(string='Motivo del rechazo comercial',
                                              copy=False, readonly=True)

    def _resumen_exhibicion(self):
        """Texto con los descuentos de exhibición del pedido ('' si no hay)."""
        self.ensure_one()
        partes = []
        for n, line in enumerate(self.line_ids.sorted('sequence'), start=1):
            if not line.exhibition or not (line.exhibicion_descuento or line.exhibicion_descuento_motor):
                continue
            texto = 'Persiana %d (%s): %s sobre la persiana' % (
                n, line.system_id.name or '', porcentaje(line.exhibicion_descuento))
            if line.exhibicion_descuento_motor:
                texto += ', %s adicional en el motor' % porcentaje(line.exhibicion_descuento_motor)
            partes.append(texto)
        return '\n'.join(partes)

    def _pedir_aprobacion_comercial(self):
        """Al guardar desde el portal: si hay descuentos de exhibición nuevos
        o cambiados, queda pendiente de Gerencia comercial (con actividad)."""
        grupo = self.env.ref('website_quotes_safra.group_safra_aprobacion_comercial',
                             raise_if_not_found=False)
        for quote in self:
            resumen = quote._resumen_exhibicion()
            if not resumen:
                if quote.aprobacion_comercial:
                    quote.write({'aprobacion_comercial': False, 'aprobacion_comercial_resumen': False})
                continue
            if quote.aprobacion_comercial in ('pendiente', 'aprobada') \
                    and quote.aprobacion_comercial_resumen == resumen:
                continue
            quote.write({'aprobacion_comercial': 'pendiente', 'aprobacion_comercial_resumen': resumen,
                         'aprobacion_comercial_motivo': False})
            quote.message_post(body=Markup(
                '<p>Descuento de exhibición pendiente de la aprobación de Gerencia comercial:</p>'
                '<ul>%s</ul>') % Markup('').join(Markup('<li>%s</li>') % t for t in resumen.split('\n')))
            for user in (grupo.user_ids if grupo else []):
                quote.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=user.id,
                    summary='Aprobar descuento de exhibición',
                    note='La cotización %s pide descuentos de exhibición: %s' % (quote.name, resumen))

    def _cerrar_actividades_comerciales(self, nota):
        self.activity_ids.filtered(
            lambda a: a.summary == 'Aprobar descuento de exhibición').action_feedback(feedback=nota)

    def _revisar_grupo_comercial(self):
        if not self.env.user.has_group('website_quotes_safra.group_safra_aprobacion_comercial'):
            raise UserError('Solo Gerencia comercial (grupo «Cotizador Safra: Aprobar descuentos de '
                            'exhibición») puede aprobar o rechazar el descuento de exhibición.')

    def action_aprobar_comercial(self):
        self._revisar_grupo_comercial()
        for quote in self.filtered(lambda q: q.aprobacion_comercial == 'pendiente'):
            quote.aprobacion_comercial = 'aprobada'
            quote.message_post(body='Gerencia comercial aprobó el descuento de exhibición.')
            quote._cerrar_actividades_comerciales('Aprobado')
        self._update_design_state()

    def action_rechazar_comercial(self):
        self._revisar_grupo_comercial()
        return {
            'type': 'ir.actions.act_window', 'name': 'Rechazar descuento de exhibición',
            'res_model': 'safra.quote.rechazo.comercial', 'view_mode': 'form', 'target': 'new',
            'context': {'default_quote_id': self.id},
        }


class SafraQuoteRechazoComercial(models.TransientModel):
    _name = 'safra.quote.rechazo.comercial'
    _description = 'Rechazar el descuento de exhibición'

    quote_id = fields.Many2one('safra.quote', required=True)
    motivo = fields.Text(string='Motivo', required=True,
                         help='Lo verá el asesor para ajustar la cotización.')

    def action_rechazar(self):
        self.ensure_one()
        quote = self.quote_id
        quote._revisar_grupo_comercial()
        quote.write({'aprobacion_comercial': 'rechazada', 'aprobacion_comercial_motivo': self.motivo})
        quote.message_post(body='Gerencia comercial rechazó el descuento de exhibición: %s' % self.motivo)
        quote._cerrar_actividades_comerciales('Rechazado: %s' % self.motivo)
        quote._update_design_state()
        return {'type': 'ir.actions.act_window_close'}


# ----------------------------------------------------------------------
# Carga inicial del sprint 2 (una sola vez por base). Completa lo que el
# 2.1 cargó (plantilla de Safra del 3-nov) con lo que hace falta para
# calcular: forma de cobro, cantidades y condiciones. Solo llena lo que
# está vacío; lo que Safra ya cambió se respeta. Reunión 13-nov: no trae
# precios ni descuentos (los de cada motor y el del estampado los pone
# Safra con su lista).
# ----------------------------------------------------------------------

FORMULA_ESCUADRAS = '2 if ancho <= 1.5 else redondear_mas(ancho / 0.65)'

# Catálogo: código → (forma de cobro si sigue en la del 2.1, tipo, cantidad).
CATALOGO_2 = {
    'perfil': ('m2', 'm2_base', None, None),
    'vertical_premium': ('m2', 'm2_base', 'recargo', None),
    'bolsillo': ('m2', 'm2_tela', None, None),
    # Reunión 20-nov (Safra): hasta 1,5 m de ancho siempre 2 escuadras; de
    # ahí, una cada 65 cm redondeando hacia arriba. Una sola fórmula para la
    # variable, no una por opción.
    'escuadras': (None, None, None, FORMULA_ESCUADRAS),
    'felpa': (None, None, None, '2 * alto'),
}
# Lo que la carga inicial del sprint 2 puso en el catálogo y en las opciones
# de Enrollable, Premium, Sheer, los 2 en 1 y Riel armado cortina (REDONDEAR
# de sus hojas), antes de la reunión del 20-nov.
ESCUADRAS_ANTES_CATALOGO = 'redondear_mas(ancho / 0.65)'
ESCUADRAS_ANTES_OPCION = 'redondear(ancho / 0.65)'
# Reunión 20-nov (ajuste 12): con apertura Extremos la cortina sale en dos
# cuerpos y lleva dos abrazaderas; con las demás (izquierda, derecha, centro,
# libre), una. Extremos es «3» en las opciones de los sistemas y «extremos»
# en el catálogo del campo.
FORMULA_ABRAZADERA = "2 if apertura in ('3', 'extremos') else 1"

# Reunión 13-nov: Enrollable 2 en 1 y Sheer 2 en 1 cobran cada tela con su precio.
SISTEMAS_2EN1 = ('32', '61')

# Recargo por tubo: condición según la opción (manual o motorizado).
CONDICION_TUBO = {'manual': 'not con_motor and ancho > 3',
                  'motorizado': 'con_motor and ancho > 3.51'}

# Matriz, fila 3: campos del portal para el descuento de exhibición.
EXHIBICION_AYUDA_ANTES = ('Reemplaza el descuento del cliente sobre el precio de la persiana. Requiere la '
                          'aprobación de Gerencia comercial.')
CAMPOS_EXHIBICION = [
    ('exhibicion_descuento', '% descuento de exhibición', EXHIBICION_AYUDA, None),
    ('exhibicion_descuento_motor', '% adicional del motor (exhibición)',
     'Se suma al descuento del modelo de motor.', 'motor'),
]

class SafraSystemPrecios2(models.Model):
    _inherit = 'safra.system'

    @api.model
    def _ajuste_precios_2(self, _ids=None):
        """Una sola vez por base (desde _una_vez)."""
        Variable = self.env['safra.precio.variable'].sudo().with_context(active_test=False)
        Linea = self.env['safra.precio.variable.linea'].sudo()
        for code, (forma_antes, forma, tipo, cantidad) in CATALOGO_2.items():
            variable = Variable.search([('code', '=', code)], limit=1)
            if not variable:
                continue
            vals = {}
            if forma and variable.forma_cobro == forma_antes:
                vals['forma_cobro'] = forma
                if tipo:
                    vals['tipo'] = tipo
            if cantidad and not variable.formula_cantidad:
                vals['formula_cantidad'] = cantidad
            if vals:
                variable.write(vals)
        for linea in Linea.search([]):
            vals = {campo: valor for campo, valor in Linea._valores_iniciales(
                linea.system_id, linea.variable_id, linea.opcion).items() if not linea[campo]}
            if vals:
                linea.write(vals)
        self._campos_exhibicion()
        self.env['safra.validation.rule']._crear_reglas_barrido(R17.REGLAS_EXHIBICION)

    @api.model
    def _ajuste_precios_13416(self, _ids=None):
        """Reunión 13-nov y tarea 13416, una sola vez por base (desde
        _una_vez): los 2 en 1 cobran cada tela con su precio, los descuentos
        no se suman (se aplica el mayor), la unificación de mando se cobra por
        salto de tubo y el tope de exhibición es de la suma con el descuento
        de la tela. Lo que Safra ya cambió se respeta."""
        System = self.sudo().with_context(active_test=False)
        for system in System.search([('code', 'in', list(SISTEMAS_2EN1)), ('cobro_telas', '=', 'mayor')]):
            system.cobro_telas = 'suma'
        Param = self.env['ir.config_parameter'].sudo()
        if Param.get_param('safra.descuento_modo') != 'mayor':
            Param.set_param('safra.descuento_modo', 'mayor')
        Variable = self.env['safra.precio.variable'].sudo().with_context(active_test=False)
        unificacion = Variable.search([('code', '=', 'unificacion')], limit=1)
        if unificacion and not unificacion.formula_cantidad:
            unificacion.formula_cantidad = 'saltos_unificacion * ancho'
        regla = self.env['safra.validation.rule'].sudo().with_context(active_test=False)._por_clave(
            ['V_EXHIBICION_DESCUENTO_MAX'])
        if regla and (regla.condition_code or '').strip() == R17.EXHIBICION_CONDICION_ANTES:
            regla.write({'condition_code': R17.EXHIBICION_CONDICION, 'message': R17.EXHIBICION_MENSAJE})
        campo = self.env['safra.field'].sudo().with_context(active_test=False).search(
            [('code', '=', 'exhibicion_descuento')], limit=1)
        if campo and (campo.help_text or '').strip() == EXHIBICION_AYUDA_ANTES:
            campo.help_text = EXHIBICION_AYUDA

    @api.model
    def _unificacion_por_salto(self, _ids=None):
        """El portal guarda en Unificación de mando el nombre del tubo («R24»),
        no el código de la opción del campo («r24»): cada sistema y vigencia
        pasa a tener una sola opción «Por salto de tubo» (código *), con el
        valor de un salto (el menor de sus opciones con valor). Las opciones
        anteriores quedan sin aplicar."""
        Linea = self.env['safra.precio.variable.linea'].sudo()
        grupos = {}
        for linea in Linea.search([('field_id.code', 'in', list(CAMPOS_CUALQUIER_VALOR))]):
            grupos.setdefault((linea.system_id, linea.variable_id, linea.field_id, linea.vigencia), Linea)
            grupos[(linea.system_id, linea.variable_id, linea.field_id, linea.vigencia)] |= linea
        for (system, variable, field, vigencia), lineas in grupos.items():
            if lineas.filtered(lambda l: (l.opcion_valor or '').strip() == CUALQUIER_VALOR):
                continue
            valores = [l.valor for l in lineas if l.valor]
            Linea.create({
                'system_id': system.id, 'variable_id': variable.id, 'field_id': field.id,
                'opcion_valor': CUALQUIER_VALOR, 'opcion': CAMPOS_CUALQUIER_VALOR[field.code],
                'valor': min(valores) if valores else 0.0, 'vigencia': vigencia,
                'sequence': min(lineas.mapped('sequence')),
            })
            lineas.write({'aplica': False})

    @api.model
    def _valores_opcion_portal(self, _ids=None):
        """Las opciones de los campos de Referencias en Variables por sistema
        llevan el valor que guarda el portal (p. ej. los controles se guardan
        como «ref-<id>», no por el código del artículo): las que no coinciden
        se corrigen por su nombre, si es uno solo."""
        Linea = self.env['safra.precio.variable.linea'].sudo()
        cache = {}
        for linea in Linea.search([('field_id.field_type', '=', 'ref_categoria'), ('system_id', '!=', False)]):
            clave = (linea.system_id.id, linea.field_id.id)
            if clave not in cache:
                cache[clave] = linea.system_id._opciones_precio(linea.field_id)
            opciones = cache[clave]
            if (linea.opcion_valor or '') in {v for v, _e in opciones} or \
                    (linea.opcion_valor or '').startswith(ETIQUETA):
                continue
            nuevos = [v for v, e in opciones if normalizar(e) == normalizar(linea.opcion)]
            if len(nuevos) != 1:
                continue
            ocupado = Linea.search_count([
                ('id', '!=', linea.id), ('system_id', '=', linea.system_id.id),
                ('variable_id', '=', linea.variable_id.id), ('field_id', '=', linea.field_id.id),
                ('opcion_valor', '=', nuevos[0]), ('opcion', '=', linea.opcion or False),
                ('vigencia', '=', linea.vigencia)])
            if not ocupado:
                linea.opcion_valor = nuevos[0]

    @api.model
    def _opciones_de_precio(self, _ids=None):
        """17-nov: crea el catálogo de opciones desde Variables por sistema y
        pasa a «Opciones» los descuentos de accesorios que tenían el código
        escrito (columna opcion_valor, que se quita)."""
        Opcion = self.env['safra.precio.opcion'].sudo()
        Linea = self.env['safra.precio.variable.linea'].sudo().with_context(active_test=False)
        Opcion._registrar(Linea.search([('opcion_valor', '!=', False)]))
        cr = self.env.cr
        cr.execute("""SELECT 1 FROM information_schema.columns
                       WHERE table_name = 'safra_precio_descuento' AND column_name = 'opcion_valor'""")
        if cr.fetchone():
            cr.execute("""SELECT id, variable_id, trim(opcion_valor) FROM safra_precio_descuento
                           WHERE variable_id IS NOT NULL AND coalesce(trim(opcion_valor), '') <> ''""")
            Descuento = self.env['safra.precio.descuento'].sudo().with_context(active_test=False)
            for descuento_id, variable_id, valor in cr.fetchall():
                opcion = Opcion.search([('variable_id', '=', variable_id), ('valor', '=', valor)], limit=1) \
                    or Opcion.create({'variable_id': variable_id, 'valor': valor, 'name': valor})
                descuento = Descuento.browse(descuento_id)
                descuento.write({'opcion_ids': [(4, opcion.id)], 'autorizado_id': descuento.autorizado_id.id})
        plantilla = self.env.ref('website_quotes_safra.exportar_descuento', raise_if_not_found=False)
        if plantilla:
            plantilla.export_fields.filtered(lambda l: l.name == 'opcion_valor').write({'name': 'opcion_ids'})

    @api.model
    def _plantilla_sin_control(self, _ids=None):
        """Reunión 20-nov (ajustes 4 y 9): lo que baja el motor sin control en la
        plantilla de Variables por sistema y la combinación de telas del 2 en
        1 en la de la lista de precio base (para importar)."""
        plantilla = self.env.ref('website_quotes_safra.exportar_variable_linea', raise_if_not_found=False)
        if plantilla:
            nombres = plantilla.export_fields.mapped('name')
            plantilla.export_fields = [(0, 0, {'name': n}) for n in ('sin_control_tipo', 'descuento_sin_control')
                                       if n not in nombres]
        # Ajuste 9: la combinación de telas del 2 en 1 en la lista base.
        base = self.env.ref('website_quotes_safra.exportar_precio_base', raise_if_not_found=False)
        if base:
            nombres = base.export_fields.mapped('name')
            base.export_fields = [(0, 0, {'name': n}) for n in ('fabric2_id', 'color2_id') if n not in nombres]

    @api.model
    def _ajuste_abrazadera_extremos(self, _ids=None):
        """Reunión 20-nov (ajuste 12), una sola vez por base: la Cantidad de
        la variable Abrazadera cobra dos con apertura Extremos, si la variable
        no tiene ya una fórmula."""
        variable = self.env['safra.precio.variable'].sudo().with_context(active_test=False).search(
            [('code', '=', 'abrazadera')], limit=1)
        if variable and not (variable.formula_cantidad or '').strip():
            variable.formula_cantidad = FORMULA_ABRAZADERA

    @api.model
    def _ajuste_escuadras_minimo(self, _ids=None):
        """Reunión 20-nov, una sola vez por base: la Cantidad de las escuadras
        es una sola, la del catálogo (mínimo 2 hasta 1,5 m; de ahí una cada
        65 cm hacia arriba). Cambia el catálogo si sigue con la fórmula de la
        carga inicial y quita de las opciones la que esa carga les puso, para
        que tomen la del catálogo; lo que Safra escribió se respeta."""
        variable = self.env['safra.precio.variable'].sudo().with_context(active_test=False).search(
            [('code', '=', 'escuadras')], limit=1)
        if not variable:
            return
        if (variable.formula_cantidad or '').strip() in ('', ESCUADRAS_ANTES_CATALOGO):
            variable.formula_cantidad = FORMULA_ESCUADRAS
        self.env['safra.precio.variable.linea'].sudo().with_context(active_test=False).search([
            ('variable_id', '=', variable.id), ('formula_cantidad', '=', ESCUADRAS_ANTES_OPCION),
        ]).write({'formula_cantidad': False})

    @api.model
    def _ajuste_vertical_irregular(self, _ids=None):
        """La lista de SAP trae la vertical irregular con su propio precio (ya
        con el 30 %): la variable «Vertical irregular» que creó el módulo
        queda sin aplicar, si sigue como la dejó (30 % y sin nota)."""
        from .safra_precio import VARIABLES_SISTEMA
        nota = next(n for c, _s, _o, _v, _a, n in VARIABLES_SISTEMA if c == 'vertical_irregular')
        lineas = self.env['safra.precio.variable.linea'].sudo().search([
            ('variable_id.code', '=', 'vertical_irregular'), ('aplica', '=', True), ('valor', '=', 30),
            ('nota', '=', False)])
        lineas.write({'aplica': False, 'nota': nota})

    @api.model
    def _plantillas_importar(self, _ids=None):
        """19-nov: la plantilla «Variables por sistema (para importar)» trae
        también Campo, Condición y Cantidad (fórmula), para cargar por Excel
        las fórmulas de cada opción; en las bases que ya la tienen se agregan
        al final. Las tres plantillas pierden la columna «id»: la exportación
        compatible con importación ya la pone de primero y quedaba repetida
        («Para importar, seleccione un campo…»). Lo demás que Safra les haya
        puesto se deja."""
        for nombre in ('exportar_precio_base', 'exportar_variable_linea', 'exportar_descuento'):
            plantilla = self.env.ref('website_quotes_safra.%s' % nombre, raise_if_not_found=False)
            if not plantilla:
                continue
            plantilla = plantilla.sudo()
            plantilla.export_fields.filtered(lambda l: l.name == 'id').unlink()
            if nombre == 'exportar_variable_linea':
                tiene = set(plantilla.export_fields.mapped('name'))
                nuevas = [n for n in ('field_id', 'condicion', 'formula_cantidad') if n not in tiene]
                if nuevas:
                    plantilla.write({'export_fields': [(0, 0, {'name': n}) for n in nuevas]})

    @api.model
    def _campos_exhibicion(self):
        """Matriz, fila 3: los descuentos de exhibición en el portal, debajo
        de Exhibición y solo para su grupo, en los sistemas que la tienen."""
        Field = self.env['safra.field'].sudo().with_context(active_test=False)
        Mapping = self.env['safra.system.field'].sudo().with_context(active_test=False)
        exhibicion = Field.search([('code', '=', 'exhibition')], limit=1)
        if not exhibicion:
            return
        for code, name, ayuda, requiere in CAMPOS_EXHIBICION:
            campo = Field.search([('code', '=', code)], limit=1) or Field.create({
                'code': code, 'name': name, 'field_type': 'float', 'help_text': ayuda,
                'section_id': exhibicion.section_id.id, 'group_id': exhibicion.group_id.id,
                'depends_field_id': exhibicion.id, 'depends_value': '1',
                'sequence': exhibicion.sequence + 1,
            })
            for mapping in Mapping.search([('field_id', '=', exhibicion.id), ('active', '=', True)]):
                system = mapping.system_id
                if requiere and not system.mapping_ids.filtered(
                        lambda m: m.active and m.field_id.code == requiere):
                    continue
                if not Mapping.search_count([('system_id', '=', system.id), ('field_id', '=', campo.id)]):
                    Mapping.create({'system_id': system.id, 'field_id': campo.id,
                                    'sequence': mapping.sequence + 1})


class SafraPrecioDescuentoLinea(models.Model):
    """Reunión 20-nov (ajuste 16): una lista de descuentos con todas las
    telas, cada una con su %, como la lista de precio base: se trae, se
    exporta, se llena en Excel y se importa. 25-nov: sirve también para la
    promoción del mes (ya no hay «% promoción del mes» en la lista base) y
    cada línea puede ser de un sistema, como las filas de la lista base."""
    _name = 'safra.precio.descuento.linea'
    _description = 'Descuento de una tela en una lista de descuentos'
    _order = 'descuento_id, system_id, fabric_id, color_id, fabric2_id, color2_id, id'

    descuento_id = fields.Many2one('safra.precio.descuento', string='Descuento', required=True,
                                   ondelete='cascade', index=True,
                                   domain="[('aplica_a', '=', 'persiana')]")
    codigo_lista = fields.Char(related='descuento_id.codigo_lista', string='Código de la lista', store=True)
    tipo = fields.Selection(related='descuento_id.tipo', string='Tipo')
    fecha_inicio = fields.Date(related='descuento_id.fecha_inicio', string='Desde')
    fecha_fin = fields.Date(related='descuento_id.fecha_fin', string='Hasta')
    system_id = fields.Many2one('safra.system', string='Sistema', ondelete='cascade', index=True,
                                help='Vacío: todos los sistemas del descuento. La línea de un sistema manda sobre la '
                                     'de todos.')
    # 26-nov: solo telas (no las referencias de otras categorías: Abrazadera,
    # Control… cuyas líneas no tienen nombre).
    fabric_id = fields.Many2one('safra.fabric', string='Tela / referencia', required=True, ondelete='cascade',
                                index=True, domain=lambda self: self.env['safra.fabric']._domain_telas())
    color_id = fields.Many2one('safra.fabric.color', string='Color', ondelete='cascade',
                               domain="[('fabric_id', '=', fabric_id)]",
                               help='Vacío: todos los colores de la tela. La línea de un color manda sobre la de '
                                    'toda la tela.')
    # 25-nov (Safra): la combinación 2 en 1, como «Combinada con» de la
    # Lista de precio base.
    fabric2_id = fields.Many2one(
        'safra.fabric', string='Combinada con', ondelete='cascade', index=True,
        domain=lambda self: self.env['safra.fabric']._domain_telas(),
        help='2 en 1 y persianas de varias telas: la línea aplica cuando la persiana lleva la tela (y el '
             'color) y, en otro espacio, esta tela; va sobre las dos y manda sobre la línea de cada tela '
             'sola. Vacío: la tela sola.')
    # 26-nov (Safra): la combinación lleva también el color de la segunda tela.
    color2_id = fields.Many2one(
        'safra.fabric.color', string='Color combinado', ondelete='cascade',
        domain="[('fabric_id', '=', fabric2_id)]",
        help='El color de la tela de «Combinada con». Vacío: todos sus colores. La línea con el color '
             'manda sobre la de todos.')
    porcentaje = fields.Float(string='% descuento', digits=(5, 2), required=True,
                              help='15 = 15 %. El de esta tela en la lista.')

    @api.depends('descuento_id', 'system_id', 'fabric_id', 'color_id', 'fabric2_id', 'color2_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = ' · '.join(p for p in (
                rec.descuento_id.name, rec.system_id.name, rec._nombre_telas()) if p)

    def _nombre_telas(self):
        self.ensure_one()
        tela = ' '.join(p for p in (self.fabric_id.name, self.color_id.name) if p)
        if not self.fabric2_id:
            return tela
        return '%s + %s' % (tela, ' '.join(p for p in (self.fabric2_id.name, self.color2_id.name) if p))

    @api.constrains('descuento_id', 'system_id', 'fabric_id', 'color_id', 'fabric2_id', 'color2_id', 'porcentaje')
    def _check_linea(self):
        for rec in self:
            if not 0 <= rec.porcentaje <= 100:
                raise ValidationError('El %% de descuento de %s debe estar entre 0 y 100.' % rec.display_name)
            if rec.color_id and rec.color_id.fabric_id != rec.fabric_id:
                raise ValidationError('El color %s no es de la tela %s.' % (rec.color_id.name, rec.fabric_id.name))
            if rec.system_id and rec.descuento_id.system_ids and rec.system_id not in rec.descuento_id.system_ids:
                raise ValidationError('El sistema %s no está en los sistemas del descuento %s.' % (
                    rec.system_id.name, rec.descuento_id.name))
            if rec.fabric2_id and rec.fabric2_id == rec.fabric_id:
                raise ValidationError('En %s, «Combinada con» debe ser otra tela.' % rec.display_name)
            if rec.color2_id and rec.color2_id.fabric_id != rec.fabric2_id:
                raise ValidationError('El color combinado %s no es de la tela %s.' % (
                    rec.color2_id.name, rec.fabric2_id.name or '(sin «Combinada con»)'))
            if self.search_count([('id', '!=', rec.id), ('descuento_id', '=', rec.descuento_id.id),
                                  ('system_id', '=', rec.system_id.id),
                                  ('fabric_id', '=', rec.fabric_id.id), ('color_id', '=', rec.color_id.id),
                                  ('fabric2_id', '=', rec.fabric2_id.id), ('color2_id', '=', rec.color2_id.id)]):
                raise ValidationError('La tela %s ya está en la lista %s.' % (
                    ' · '.join(p for p in (rec.system_id.name, rec._nombre_telas()) if p),
                    rec.descuento_id.name))

    @api.onchange('fabric_id')
    def _onchange_fabric_id(self):
        if self.color_id and self.color_id.fabric_id != self.fabric_id:
            self.color_id = False

    @api.onchange('fabric2_id')
    def _onchange_fabric2_id(self):
        if self.color2_id and self.color2_id.fabric_id != self.fabric2_id:
            self.color2_id = False

    def _colores_de_sus_telas(self, vals):
        """Al importar, el color llega por su nombre («Blanco» está en muchas
        telas): se cambia por el del mismo nombre en la tela de la fila (y el
        color combinado, en la de «Combinada con»)."""
        Fabric, Color = self.env['safra.fabric'], self.env['safra.fabric.color']
        for campo_color, campo_tela in (('color_id', 'fabric_id'), ('color2_id', 'fabric2_id')):
            if not vals.get(campo_color):
                continue
            tela = Fabric.browse(vals[campo_tela]) if campo_tela in vals else self[campo_tela]
            if tela:
                vals[campo_color] = Color.browse(vals[campo_color])._de_las_telas(tela).id
        return vals

    def write(self, vals):
        if len(self) == 1 and (vals.get('color_id') or vals.get('color2_id')):
            vals = self._colores_de_sus_telas(dict(vals))
        return super().write(vals)

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._colores_de_sus_telas(dict(vals)) for vals in vals_list]
        if not self.env.context.get('import_file'):
            return super().create(vals_list)
        # Al importar sin la columna id, la tela que ya está en la lista se
        # actualiza en lugar de chocar.
        filas, nuevos = [], []
        for vals in vals_list:
            fila = self.search([('descuento_id', '=', vals.get('descuento_id')),
                                ('system_id', '=', vals.get('system_id') or False),
                                ('fabric_id', '=', vals.get('fabric_id')),
                                ('color_id', '=', vals.get('color_id') or False),
                                ('fabric2_id', '=', vals.get('fabric2_id') or False),
                                ('color2_id', '=', vals.get('color2_id') or False)], limit=1)
            if fila:
                fila.write({k: v for k, v in vals.items() if k == 'porcentaje'})
                filas.append(fila)
            else:
                filas.append(len(nuevos))
                nuevos.append(vals)
        creados = super().create(nuevos)
        return self.browse([f.id if isinstance(f, models.BaseModel) else creados[f].id for f in filas])


class SafraPrecioDescuentoTelas(models.Model):
    _inherit = 'safra.precio.descuento'

    linea_ids = fields.One2many(
        'safra.precio.descuento.linea', 'descuento_id', string='Telas',
        help='La lista de telas del descuento, cada una con su % (y su sistema). Con telas, el '
             'descuento aplica solo a ellas (Telas / referencias y Colores de arriba no se usan).')
    lineas_count = fields.Integer(string='Telas en la lista', compute='_compute_lineas_count')
    # 26-nov (Safra): la lista base puede tener un solo precio por tela y el
    # descuento ir por color: «Traer telas» trae entonces una línea por color.
    traer_colores = fields.Boolean(
        string='Traer por color', default=True,
        help='Marcada: «Traer telas» trae una línea por cada color activo de la tela (y, en la '
             'combinación 2 en 1, por cada color de las dos telas), aunque la Lista de precio base '
             'tenga un solo precio para todos los colores. Desmarcada: una línea por fila de la '
             'lista base.')

    @api.depends('linea_ids')
    def _compute_lineas_count(self):
        for rec in self:
            rec.lineas_count = len(rec.linea_ids)

    def action_traer_telas(self):
        """25-nov: una línea por cada fila de la Lista de precio base (sistema,
        tela y color, sin repetir por vigencia), de los sistemas, telas y
        colores del descuento si los tiene, con el % del descuento: la misma
        lista de los precios, para cambiar solo las que van distinto o
        exportarla y llenarla en Excel. La fila de una combinación 2 en 1
        trae su «Combinada con» y su «Color combinado»; las de los sistemas
        sin tela no entran. 26-nov: con «Traer por color», la fila sin color
        trae una línea por cada color activo de la tela (en la combinación,
        de las dos telas), con el % de la línea sin color si ya estaba. Si se
        pulsa otra vez, solo agrega las que falten."""
        Linea = self.env['safra.precio.descuento.linea']
        Color = self.env['safra.fabric.color'].sudo()
        for rec in self:
            dominio = [('fabric_id', '!=', False)]
            if rec.system_ids:
                dominio.append(('system_id', 'in', rec.system_ids.ids))
            if rec.fabric_ids:
                dominio.append(('fabric_id', 'in', rec.fabric_ids.ids))
            if rec.color_ids:
                dominio += ['|', ('color_id', '=', False), ('color_id', 'in', rec.color_ids.ids)]
            filas = self.env['safra.precio.base'].search(dominio)
            colores = {}

            def colores_de(tela, color, propios=None):
                if color or not tela or not rec.traer_colores:
                    return [color]
                if tela not in colores:
                    colores[tela] = Color.search([('fabric_id', '=', tela.id)])
                lista = colores[tela].filtered(lambda c: not propios or c in propios)
                return list(lista) or [color]

            ya = {(l.system_id.id, l.fabric_id.id, l.color_id.id, l.fabric2_id.id, l.color2_id.id): l.porcentaje
                  for l in rec.linea_ids}
            nuevas = {}
            for fila in filas.sorted(lambda f: (f.system_id.name or '', f.fabric_id.name or '', f.color_id.name or '',
                                                f.fabric2_id.name or '', f.color2_id.name or '')):
                general = (fila.system_id.id, fila.fabric_id.id, fila.color_id.id, fila.fabric2_id.id,
                           fila.color2_id.id)
                pct = ya.get(general, rec.porcentaje)
                for color in colores_de(fila.fabric_id, fila.color_id, rec.color_ids):
                    for color2 in colores_de(fila.fabric2_id, fila.color2_id):
                        clave = (fila.system_id.id, fila.fabric_id.id, color.id, fila.fabric2_id.id, color2.id)
                        if clave in ya or clave in nuevas:
                            continue
                        nuevas[clave] = {'descuento_id': rec.id, 'system_id': fila.system_id.id,
                                         'fabric_id': fila.fabric_id.id, 'color_id': color.id or False,
                                         'fabric2_id': fila.fabric2_id.id or False,
                                         'color2_id': color2.id or False, 'porcentaje': pct}
            Linea.create(list(nuevas.values()))
        return True

    @api.model
    def _promocion_mes_a_descuentos(self):
        """25-nov, una vez por base: el «% promoción del mes» que tenían las
        filas de la Lista de precio base pasa a un Descuento de tipo
        Promoción del mes por vigencia, con una línea por fila (sistema, tela
        y color, y la combinación 2 en 1 con su «Combinada con»). Ya no es un
        campo: se lee la columna directo, si la base todavía la tiene (corre
        antes de que la actualización la borre). También se ajustan las
        plantillas de exportar de la lista base y de los descuentos por tela."""
        cr = self.env.cr
        self.env.flush_all()
        plantilla = self.env.ref('website_quotes_safra.exportar_precio_base', raise_if_not_found=False)
        if plantilla:
            plantilla.export_fields.filtered(lambda l: l.name == 'descuento').unlink()
        plantilla = self.env.ref('website_quotes_safra.exportar_descuento_linea', raise_if_not_found=False)
        if plantilla and 'system_id' not in plantilla.export_fields.mapped('name'):
            plantilla.export_fields = [(5, 0, 0)] + [(0, 0, {'name': n}) for n in (
                'descuento_id', 'system_id', 'fabric_id', 'color_id', 'fabric2_id', 'color2_id', 'porcentaje')]
        cr.execute("SELECT 1 FROM information_schema.columns "
                   "WHERE table_name = 'safra_precio_base' AND column_name = 'descuento'")
        if not cr.fetchone():
            return True
        cr.execute("""SELECT system_id, fabric_id, color_id, fabric2_id, color2_id, vigencia, descuento
                        FROM safra_precio_base
                       WHERE active AND descuento IS NOT NULL AND descuento > 0
                       ORDER BY vigencia, id""")
        filas = cr.fetchall()
        Descuento = self.sudo()
        por_vigencia = {}
        for system_id, fabric_id, color_id, fabric2_id, color2_id, vigencia, pct in filas:
            try:
                mes, anio = int(vigencia[:2]), int(vigencia[2:])
                desde = date(anio, mes, 1)
            except (TypeError, ValueError):
                continue
            hasta = desde + relativedelta(months=1, days=-1)
            nombre = 'Promoción del mes %s/%s' % (vigencia[:2], vigencia[2:])
            if not fabric_id:
                continue
            if vigencia not in por_vigencia:
                por_vigencia[vigencia] = Descuento.create({
                    'name': nombre, 'codigo_lista': vigencia, 'tipo': 'mes', 'aplica_a': 'persiana',
                    'porcentaje': 0, 'fecha_inicio': desde, 'fecha_fin': hasta,
                    'nota': 'Venía del % promoción del mes de la Lista de precio base.'})
            descuento = por_vigencia[vigencia]
            if not descuento.linea_ids.filtered(lambda l: (l.system_id.id, l.fabric_id.id, l.color_id.id,
                                                           l.fabric2_id.id, l.color2_id.id)
                                                == (system_id, fabric_id, color_id, fabric2_id, color2_id)):
                self.env['safra.precio.descuento.linea'].sudo().create({
                    'descuento_id': descuento.id, 'system_id': system_id, 'fabric_id': fabric_id,
                    'color_id': color_id or False, 'fabric2_id': fabric2_id or False,
                    'color2_id': color2_id or False, 'porcentaje': pct})
        return True

    @api.model
    def _descuento_linea_combinada(self):
        """25-nov, una vez por base: la plantilla «Descuentos por tela (para
        importar)» lleva la columna «Combinada con» después del color."""
        plantilla = self.env.ref('website_quotes_safra.exportar_descuento_linea', raise_if_not_found=False)
        if plantilla and 'fabric2_id' not in plantilla.export_fields.mapped('name'):
            nombres = plantilla.export_fields.mapped('name')
            pos = nombres.index('color_id') + 1 if 'color_id' in nombres else len(nombres)
            nombres.insert(pos, 'fabric2_id')
            plantilla.export_fields = [(5, 0, 0)] + [(0, 0, {'name': n}) for n in nombres]
        return True

    @api.model
    def _descuento_linea_color2(self):
        """26-nov, una vez por base: la plantilla «Descuentos por tela (para
        importar)» lleva la columna «Color combinado» después de «Combinada
        con»."""
        plantilla = self.env.ref('website_quotes_safra.exportar_descuento_linea', raise_if_not_found=False)
        if plantilla and 'color2_id' not in plantilla.export_fields.mapped('name'):
            nombres = plantilla.export_fields.mapped('name')
            pos = nombres.index('fabric2_id') + 1 if 'fabric2_id' in nombres else len(nombres)
            nombres.insert(pos, 'color2_id')
            plantilla.export_fields = [(5, 0, 0)] + [(0, 0, {'name': n}) for n in nombres]
        return True

    def action_ver_telas(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'website_quotes_safra.action_safra_precio_descuento_linea')
        action['domain'] = [('descuento_id', '=', self.id)]
        action['context'] = {'default_descuento_id': self.id}
        action['name'] = 'Telas de %s' % self.name
        return action


class SafraPrecioDescuentoAccesorio(models.Model):
    """24-nov: los descuentos de accesorios en lista, como los de telas y como
    el Excel de descuentos del mes de Safra: cada fila con el accesorio, la
    opción, el sistema y su %. Se trae, se exporta, se llena en Excel y se
    importa, en vez de crear un descuento por accesorio."""
    _name = 'safra.precio.descuento.accesorio'
    _description = 'Descuento de un accesorio en una lista de descuentos'
    _order = 'descuento_id, variable_id, opcion_id, system_id, id'

    descuento_id = fields.Many2one('safra.precio.descuento', string='Descuento', required=True,
                                   ondelete='cascade', index=True, domain="[('aplica_a', '=', 'accesorio')]")
    codigo_lista = fields.Char(related='descuento_id.codigo_lista', string='Código de la lista', store=True)
    tipo = fields.Selection(related='descuento_id.tipo', string='Tipo')
    fecha_inicio = fields.Date(related='descuento_id.fecha_inicio', string='Desde')
    fecha_fin = fields.Date(related='descuento_id.fecha_fin', string='Hasta')
    system_id = fields.Many2one('safra.system', string='Sistema', ondelete='cascade', index=True,
                                help='Vacío: todos los sistemas del descuento. La línea de un sistema manda sobre la '
                                     'de todos.')
    variable_id = fields.Many2one('safra.precio.variable', string='Accesorio', required=True, ondelete='cascade',
                                  index=True)
    opcion_id = fields.Many2one('safra.precio.opcion', string='Opción', ondelete='cascade', index=True,
                                domain="[('variable_id', '=', variable_id)]",
                                help='Vacío: todas las opciones del accesorio. La línea de una opción manda sobre la '
                                     'de todo el accesorio.')
    opcion_valor = fields.Char(related='opcion_id.valor', string='Código de la opción')
    porcentaje = fields.Float(string='% descuento', digits=(5, 2), required=True,
                              help='15 = 15 %. El de este accesorio en la lista.')

    @api.depends('descuento_id', 'variable_id', 'opcion_id', 'system_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = ' · '.join(p for p in (
                rec.descuento_id.name, rec.variable_id.name, rec.opcion_id.name, rec.system_id.name) if p)

    @api.constrains('descuento_id', 'system_id', 'variable_id', 'opcion_id', 'porcentaje')
    def _check_linea(self):
        for rec in self:
            if not 0 <= rec.porcentaje <= 100:
                raise ValidationError('El %% de descuento de %s debe estar entre 0 y 100.' % rec.display_name)
            if rec.opcion_id and rec.opcion_id.variable_id != rec.variable_id:
                raise ValidationError('La opción %s no es del accesorio %s.' % (
                    rec.opcion_id.display_name, rec.variable_id.name))
            if rec.system_id and rec.descuento_id.system_ids and rec.system_id not in rec.descuento_id.system_ids:
                raise ValidationError('El sistema %s no está en los sistemas del descuento %s.' % (
                    rec.system_id.name, rec.descuento_id.name))
            if self.search_count([('id', '!=', rec.id), ('descuento_id', '=', rec.descuento_id.id),
                                  ('system_id', '=', rec.system_id.id), ('variable_id', '=', rec.variable_id.id),
                                  ('opcion_id', '=', rec.opcion_id.id)]):
                raise ValidationError('%s ya está en la lista %s.' % (
                    ' · '.join(p for p in (rec.variable_id.name, rec.opcion_id.display_name, rec.system_id.name)
                               if p), rec.descuento_id.name))

    @api.onchange('variable_id')
    def _onchange_variable_id(self):
        if self.opcion_id and self.opcion_id.variable_id != self.variable_id:
            self.opcion_id = False

    @api.model
    def _ajustar_opcion(self, vals):
        """Sin Accesorio, el de la opción; si la opción es de otro accesorio
        (al importar, «Sí (1)» se repite en varios), la del mismo código en el
        accesorio de la fila."""
        if not vals.get('opcion_id'):
            return vals
        opcion = self.env['safra.precio.opcion'].browse(vals['opcion_id'])
        if not vals.get('variable_id'):
            return dict(vals, variable_id=opcion.variable_id.id)
        if opcion.variable_id.id != vals['variable_id']:
            otra = opcion.search([('variable_id', '=', vals['variable_id']), ('valor', '=', opcion.valor)], limit=1)
            if otra:
                return dict(vals, opcion_id=otra.id)
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [self._ajustar_opcion(vals) for vals in vals_list]
        if not self.env.context.get('import_file'):
            return super().create(vals_list)
        # Al importar sin la columna id, el accesorio que ya está en la lista
        # se actualiza en lugar de chocar.
        filas, nuevos = [], []
        for vals in vals_list:
            fila = self.search([('descuento_id', '=', vals.get('descuento_id')),
                                ('system_id', '=', vals.get('system_id') or False),
                                ('variable_id', '=', vals.get('variable_id')),
                                ('opcion_id', '=', vals.get('opcion_id') or False)], limit=1)
            if fila:
                fila.write({k: v for k, v in vals.items() if k == 'porcentaje'})
                filas.append(fila)
            else:
                filas.append(len(nuevos))
                nuevos.append(vals)
        creados = super().create(nuevos)
        return self.browse([f.id if isinstance(f, models.BaseModel) else creados[f].id for f in filas])

    def write(self, vals):
        if 'opcion_id' in vals and len(self) == 1:
            vals = self._ajustar_opcion(dict(vals, variable_id=vals.get('variable_id') or self.variable_id.id))
        return super().write(vals)


class SafraPrecioDescuentoAccesorios(models.Model):
    _inherit = 'safra.precio.descuento'

    accesorio_ids = fields.One2many(
        'safra.precio.descuento.accesorio', 'descuento_id', string='Accesorios',
        help='24-nov: la lista de accesorios del descuento, cada uno con su %. Con accesorios, el descuento '
             'aplica solo a ellos (Accesorio y Opciones de arriba no se usan).')
    accesorios_count = fields.Integer(string='Accesorios en la lista', compute='_compute_accesorios_count')

    @api.depends('accesorio_ids')
    def _compute_accesorios_count(self):
        for rec in self:
            rec.accesorios_count = len(rec.accesorio_ids)

    def _linea_accesorio(self, system, variable, valor):
        """La línea de la lista de accesorios para ese sistema, accesorio y
        código de opción: la de la opción manda sobre la de todo el
        accesorio, y la del sistema sobre la de todos."""
        self.ensure_one()
        lineas = self.accesorio_ids.filtered(lambda l: (
            l.variable_id == variable
            and (not l.system_id or l.system_id == system)
            and (not l.opcion_id or l.opcion_id.valor == valor)))
        return lineas.sorted(lambda l: (not l.opcion_id, not l.system_id))[:1]

    def action_traer_accesorios(self):
        """Una línea por accesorio y opción de Variables por sistema (sin
        repetir por vigencia, sistema ni campo), de los sistemas del descuento
        y de su Accesorio si los tiene, con el % del descuento: la misma lista
        de los precios, para cambiar solo las que van distinto o exportarla y
        llenarla en Excel. Hallazgo R-063: todas sin sistema (aplican a los
        sistemas del descuento); la de un sistema se agrega a mano. La fila
        sin opción (o con *), sin opción (todo el accesorio). Si se pulsa
        otra vez, solo agrega las que falten."""
        Linea = self.env['safra.precio.descuento.accesorio']
        Opcion = self.env['safra.precio.opcion']
        for rec in self:
            if rec.aplica_a != 'accesorio':
                raise UserError('«Traer accesorios» es para los descuentos que aplican a un accesorio.')
            dominio = [('aplica', '=', True)]
            if rec.system_ids:
                dominio.append(('system_id', 'in', rec.system_ids.ids + [False]))
            if rec.variable_id:
                dominio.append(('variable_id', '=', rec.variable_id.id))
            filas = self.env['safra.precio.variable.linea'].search(dominio)
            Opcion._registrar(filas)
            opciones = {(o.variable_id.id, o.valor): o
                        for o in Opcion.search([('variable_id', 'in', filas.variable_id.ids)])}
            # Hallazgo R-063 (Safra): la lista se trae sin sistema y sin
            # duplicar (una línea por accesorio y opción); la de un sistema en
            # particular se agrega a mano.
            ya = {(l.variable_id.id, l.opcion_id.id) for l in rec.accesorio_ids}
            nuevas = {}
            for fila in filas.sorted(lambda f: (f.system_id.name or '', f.variable_id.sequence, f.variable_id.id,
                                                f.opcion or '', f.opcion_valor or '')):
                valor = (fila.opcion_valor or '').strip()
                opcion = Opcion
                if valor and valor != CUALQUIER_VALOR:
                    opcion = opciones.get((fila.variable_id.id, valor))
                    if not opcion:
                        continue
                clave = (fila.variable_id.id, opcion.id)
                if clave in ya or clave in nuevas:
                    continue
                nuevas[clave] = {'descuento_id': rec.id, 'system_id': False,
                                 'variable_id': fila.variable_id.id, 'opcion_id': opcion.id or False,
                                 'porcentaje': rec.porcentaje}
            Linea.create(list(nuevas.values()))
        return True

    def action_ver_accesorios(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'website_quotes_safra.action_safra_precio_descuento_accesorio')
        action['domain'] = [('descuento_id', '=', self.id)]
        action['context'] = {'default_descuento_id': self.id}
        action['name'] = 'Accesorios de %s' % self.name
        return action


class SafraPrecioDescuentoTraslape(models.Model):
    """Hallazgo R-076 (Safra): dos descuentos del mismo tipo y alcance no
    pueden regir el mismo día (p. ej. la lista de accesorios de noviembre
    hasta el 1-dic y la de diciembre desde el 1-dic)."""
    _inherit = 'safra.precio.descuento'

    def _alcance_traslape(self):
        """(clave, renglones) de lo que hace que dos descuentos sean la misma
        lista en el tiempo: tipo, a qué aplica, los mismos sistemas y
        clientes y, sin lista, las mismas
        telas, colores, combinación, accesorio y opciones; con lista (de
        telas o de accesorios), los renglones (tela, color, combinación o
        accesorio y opción). Los de distinto alcance pueden regir juntos
        (manda el más específico o el mayor)."""
        self.ensure_one()
        con_lista = bool(self.linea_ids or self.accesorio_ids)
        clave = (self.tipo, self.aplica_a, con_lista, frozenset(self.system_ids.ids),
                 frozenset(self.partner_ids.ids))
        if con_lista:
            return clave, frozenset(
                [(l.fabric_id.id, l.color_id.id, l.fabric2_id.id, l.color2_id.id) for l in self.linea_ids]
                + [(l.variable_id.id, l.opcion_id.id) for l in self.accesorio_ids])
        return clave + (frozenset(self.fabric_ids.ids), frozenset(self.color_ids.ids),
                        frozenset(self.fabric2_ids.ids), self.variable_id.id, frozenset(self.opcion_ids.ids)), None

    def _mismo_alcance(self, otro, alcance):
        clave, renglones = alcance
        otra_clave, otros_renglones = otro._alcance_traslape()
        return clave == otra_clave and (renglones is None or bool(renglones & otros_renglones))

    def _se_cruza_con(self, otro):
        """¿Rigen algún día juntos?"""
        self.ensure_one()
        inicio, fin = self.fecha_inicio or date.min, self.fecha_fin or date.max
        return inicio <= (otro.fecha_fin or date.max) and (otro.fecha_inicio or date.min) <= fin

    @api.constrains('fecha_inicio', 'fecha_fin', 'tipo', 'aplica_a', 'active', 'partner_ids', 'system_ids',
                    'fabric_ids', 'color_ids', 'fabric2_ids', 'variable_id', 'opcion_ids')
    def _check_traslape_vigencia(self):
        fecha = lambda d: d.strftime('%d/%m/%Y') if d else 'sin fecha'
        for rec in self.filtered('active'):
            cruzan = self.search([('id', '!=', rec.id), ('tipo', '=', rec.tipo), ('aplica_a', '=', rec.aplica_a)]
                                 ).filtered(rec._se_cruza_con)
            if not cruzan:
                continue
            alcance = rec._alcance_traslape()
            otro = cruzan.filtered(lambda o: rec._mismo_alcance(o, alcance))[:1]
            if otro:
                raise ValidationError(
                    'Las fechas de «%s» (%s – %s) se cruzan con «%s» (%s – %s), del mismo tipo y alcance: '
                    'un mismo día solo puede regir una de las dos. Ajuste «Desde» o «Hasta» (p. ej. que '
                    'una termine el día antes de que empiece la otra) o archive la anterior.' % (
                        rec.name, fecha(rec.fecha_inicio), fecha(rec.fecha_fin),
                        otro.name, fecha(otro.fecha_inicio), fecha(otro.fecha_fin)))


class SafraPrecioDescuentoLineaTraslape(models.Model):
    _inherit = 'safra.precio.descuento.linea'

    # Hallazgo R-076: al llenar la lista («Traer telas» o importar) el
    # descuento pasa a ser una lista y se revisa contra las otras listas.
    @api.constrains('descuento_id')
    def _check_traslape_lista(self):
        self.descuento_id._check_traslape_vigencia()


class SafraPrecioDescuentoAccesorioTraslape(models.Model):
    _inherit = 'safra.precio.descuento.accesorio'

    @api.constrains('descuento_id')
    def _check_traslape_lista(self):
        self.descuento_id._check_traslape_vigencia()
