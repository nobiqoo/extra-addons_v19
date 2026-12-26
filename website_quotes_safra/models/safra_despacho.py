# -*- coding: utf-8 -*-
"""Campos de despacho del portal (Safra, 17-dic): documentos
«Especificación campos despacho portal Odoo», «Ciudades de despacho
(Reexpedición - Fletes)» y «Cálculo tiempo fabricación 4 pasos».

- Tipo de despacho (3.1): Ruta, Recoge en fábrica, Safra Express, Nacional o
  Exportación, según lo que se marca en el pedido y la ciudad.
- Fecha tentativa de despacho (3.2) en cuatro pasos con tablas que Safra
  edita sin desarrollo: días base por sistema, adiciones por tipo de
  despacho, día y hora de ingreso, ajustes de política (con su condición
  escrita en pantalla) y la mayor fecha de las líneas. Luego, la capacidad
  de planta y el cambio de fecha que pide el cliente.
- Reexpedición (3.3): ciudad sin destino directo; espera la autorización
  de despachos, que fija el flete.
- Empaque sugerido por línea (3.4) y flete (3.5).
- Destino de fabricación (maquila) y aprobación de cartera.
"""
import datetime as dt
import logging

import pytz
from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import test_python_expr

from .safra_panel import evaluar_formula

_logger = logging.getLogger(__name__)

DIAS_SEMANA = [('1', 'Lunes'), ('2', 'Martes'), ('3', 'Miércoles'), ('4', 'Jueves'),
               ('5', 'Viernes'), ('6', 'Sábado')]
MODOS = [('ruta', 'Ruta'), ('recoge', 'Recoge en fábrica'), ('nacional', 'Nacional')]
MODOS_ENTREGA = MODOS + [('exportacion', 'Exportación')]
TIPOS_DESPACHO = [('1', 'Ruta'), ('2', 'Recoge en fábrica'), ('3', 'Safra Express'),
                  ('4', 'Nacional'), ('5', 'Exportación')]
FLETE_OPCIONES = [('facturar', 'Facturar flete'), ('otro_pedido', 'Va con otro pedido'),
                  ('contra_entrega', 'Flete contra entrega')]
MAQUILA_OPCIONES = [('safra', 'Se fabrica en SAFRA'),
                    ('envia', 'Se envía desde SAFRA al confeccionista'),
                    ('aporta', 'Material lo aporta el confeccionista')]
MAQUILA_CATEGORIAS = [('tela', 'Tela'), ('perfileria', 'Perfilería'), ('accesorios', 'Accesorios')]
NOMBRE_DIA = dict(DIAS_SEMANA)
NOMBRE_DIA['7'] = 'Domingo'


def _minutos(hora):
    """Hora de la tabla (09:30 = 9,5) en minutos del día."""
    return int(round((hora or 0.0) * 60))


def _hhmm(minutos):
    return '%d:%02d' % divmod(int(minutos or 0), 60)


def _fecha_txt(fecha):
    return fecha.strftime('%d-%m-%Y') if fecha else ''


def _revisar_condicion(texto, que):
    """La condición se escribe como en Validaciones; se revisa la sintaxis al guardar."""
    texto = (texto or '').strip()
    if not texto:
        return
    error = test_python_expr(texto, mode='eval') and test_python_expr(texto, mode='exec')
    if error:
        raise ValidationError('%s: la condición tiene un error de escritura.\n%s' % (que, error))


class SafraDespachoRegla(models.Model):
    """Regla de despacho del producto (paso 1): indica qué filas del paso 2
    usa el sistema (General, Enrollable, Fija…). Safra agrega las que
    necesite para segmentar de otra forma."""
    _name = 'safra.despacho.regla'
    _description = 'Regla de despacho (tiempos de fabricación)'
    _order = 'sequence, id'

    name = fields.Char(string='Regla', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(string='Activo', default=True)
    description = fields.Text(string='Qué productos la usan')
    system_ids = fields.One2many('safra.system', 'despacho_regla_id', string='Sistemas')

    _name_uniq = models.Constraint('UNIQUE(name)', 'Ya existe una regla de despacho con ese nombre.')


class SafraDespachoAdicion(models.Model):
    """Paso 2: días que se suman según el tipo de despacho, la regla del
    producto, el día de la semana y la hora de ingreso. Si dos filas
    cubren el mismo caso, vale la primera (columna de orden)."""
    _name = 'safra.despacho.adicion'
    _description = 'Tiempos de fabricación: adición por tipo de despacho, día y hora'
    _order = 'sequence, id'

    sequence = fields.Integer(string='Orden', default=10)
    active = fields.Boolean(string='Activo', default=True)
    modo = fields.Selection(MODOS, string='Tipo de despacho', required=True)
    regla_id = fields.Many2one('safra.despacho.regla', string='Regla del producto', required=True,
                               ondelete='cascade')
    dia_desde = fields.Selection(DIAS_SEMANA, string='Día inicial', required=True, default='1')
    dia_hasta = fields.Selection(DIAS_SEMANA, string='Día final', required=True, default='6')
    hora_desde = fields.Float(string='Hora inicial', default=0.0,
                              help='Hora de ingreso desde la que aplica la fila (incluida).')
    hora_hasta = fields.Float(string='Hora final', default=23 + 59 / 60.0,
                              help='Hora de ingreso hasta la que aplica la fila (incluida).')
    dias = fields.Integer(string='Días adicionales')
    nota = fields.Char(string='Por qué')

    @api.constrains('dia_desde', 'dia_hasta', 'hora_desde', 'hora_hasta')
    def _check_rango(self):
        for rec in self:
            if int(rec.dia_desde) > int(rec.dia_hasta):
                raise ValidationError('El día inicial debe ser anterior o igual al día final.')
            if rec.hora_desde > rec.hora_hasta or rec.hora_hasta >= 24 or rec.hora_desde < 0:
                raise ValidationError('La hora inicial debe ser anterior o igual a la final (entre 0:00 y 23:59).')

    def _cubre(self, modo, regla, dia, minutos):
        self.ensure_one()
        return (self.modo == modo and self.regla_id == regla
                and int(self.dia_desde) <= dia <= int(self.dia_hasta)
                and _minutos(self.hora_desde) <= minutos <= _minutos(self.hora_hasta))


class SafraDespachoPolitica(models.Model):
    """Paso 3: ajustes de política (motorizado, estampado, Safra Express…).
    Cada fila suma o resta sus días si se cumple su condición y la hora de
    ingreso está en su franja. Las condiciones usan las mismas variables
    de Validaciones, más las del despacho."""
    _name = 'safra.despacho.politica'
    _description = 'Tiempos de fabricación: ajuste de política'
    _order = 'sequence, id'

    sequence = fields.Integer(string='Orden', default=10)
    active = fields.Boolean(string='Activo', default=True)
    name = fields.Char(string='Ajuste', required=True)
    dias = fields.Integer(string='Días', help='Positivo suma días; negativo los resta.')
    hora_desde = fields.Float(string='Hora inicial', default=0.0)
    hora_hasta = fields.Float(string='Hora final', default=23 + 59 / 60.0)
    condicion = fields.Text(
        string='Condición',
        help='Cuándo aplica, escrito como en Validaciones (p. ej. motorizado, express, '
             "profundidad_onda_c == '2.8'). Vacía: aplica siempre.")
    system_ids = fields.Many2many('safra.system', 'safra_despacho_politica_system_rel', 'politica_id',
                                  'system_id', string='Sistemas',
                                  help='Vacío: todos los sistemas.')
    regla_excluida_ids = fields.Many2many(
        'safra.despacho.regla', 'safra_despacho_politica_regla_rel', 'politica_id', 'regla_id',
        string='No aplica a la regla',
        help='Los productos con estas reglas de despacho no suman ni restan este ajuste (p. ej. Fija).')
    reemplaza_id = fields.Many2one(
        'safra.despacho.politica', string='No se suma con',
        help='Si este ajuste aplica, el ajuste indicado no se aplica (p. ej. la excepción de Safra '
             'Express reemplaza al Safra Express de antes de las 9:00).')
    nota = fields.Text(string='Cómo funciona')

    @api.constrains('condicion')
    def _check_condicion(self):
        for rec in self:
            _revisar_condicion(rec.condicion, rec.name or 'Ajuste de política')

    @api.constrains('hora_desde', 'hora_hasta')
    def _check_horas(self):
        for rec in self:
            if rec.hora_desde > rec.hora_hasta or rec.hora_hasta >= 24 or rec.hora_desde < 0:
                raise ValidationError('La hora inicial debe ser anterior o igual a la final (entre 0:00 y 23:59).')


class SafraDespachoFestivo(models.Model):
    _name = 'safra.despacho.festivo'
    _description = 'Festivo (no se cuenta como día hábil de despacho)'
    _order = 'fecha'

    fecha = fields.Date(string='Fecha', required=True)
    name = fields.Char(string='Festivo')

    _fecha_uniq = models.Constraint('UNIQUE(fecha)', 'Esa fecha ya está en la lista de festivos.')


class SafraDespachoEmpaque(models.Model):
    """Sección 3.4: empaque sugerido de cada línea. Vale la primera fila
    (por orden) cuya condición se cumpla. Si el pedido tiene Embalaje,
    prevalece el embalaje."""
    _name = 'safra.despacho.empaque'
    _description = 'Empaque sugerido por línea'
    _order = 'sequence, id'

    sequence = fields.Integer(string='Orden', default=10)
    active = fields.Boolean(string='Activo', default=True)
    name = fields.Char(string='Producto o condición', required=True)
    system_ids = fields.Many2many('safra.system', 'safra_despacho_empaque_system_rel', 'empaque_id',
                                  'system_id', string='Sistemas', help='Vacío: todos los sistemas.')
    modos = fields.Char(string='Tipos de despacho', compute='_compute_modos_txt')
    modo_ruta = fields.Boolean(string='Ruta', default=True)
    modo_recoge = fields.Boolean(string='Recoge en fábrica', default=True)
    modo_nacional = fields.Boolean(string='Nacional', default=True)
    condicion = fields.Text(string='Condición', help='Escrita como en Validaciones (p. ej. ancho > 2.3). '
                                                    'Vacía: siempre.')
    empaque = fields.Char(string='Empaque', required=True, help='Lo que se imprime en la etiqueta (p. ej. Caja).')
    embalaje_id = fields.Many2one(
        'safra.fabric.color', string='Referencia de embalaje',
        help='Opcional: la línea de la referencia de la categoría Embalaje, para la lista de materiales.')

    @api.depends('modo_ruta', 'modo_recoge', 'modo_nacional')
    def _compute_modos_txt(self):
        for rec in self:
            rec.modos = ', '.join(n for c, n in MODOS if rec['modo_%s' % c]) or 'Ninguno'

    @api.constrains('condicion')
    def _check_condicion(self):
        for rec in self:
            _revisar_condicion(rec.condicion, rec.name or 'Empaque sugerido')


class SafraMaquilador(models.Model):
    """Destino de fabricación: confeccionista externo (maquila). Cada uno
    tiene su ubicación especial para controlar lo que se le entrega."""
    _name = 'safra.maquilador'
    _description = 'Destino de fabricación (maquila)'
    _order = 'sequence, name'

    name = fields.Char(string='Confeccionista', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(string='Activo', default=True)
    partner_id = fields.Many2one('res.partner', string='Contacto')
    codigo_bodega = fields.Char(string='Bodega SAP', help='Se muestra en el portal junto al nombre.')
    location_id = fields.Many2one(
        'stock.location', string='Ubicación de control', domain=[('usage', '=', 'internal')],
        help='Ubicación especial de la bodega donde se controla lo que se le entrega al confeccionista.')

    @api.depends('name', 'codigo_bodega')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s (Bodega SAP: %s)' % (rec.name, rec.codigo_bodega) if rec.codigo_bodega \
                else rec.name


class ResCity(models.Model):
    """Ciudades de despacho (Excel «Ciudades de despacho (Reexpedición -
    Fletes)»): destino directo, flete y transportadora."""
    _inherit = 'res.city'

    safra_destino_directo = fields.Boolean(
        string='Destino directo',
        help='Sin marcar: el pedido a esta ciudad es reexpedición y espera la autorización de despachos.')
    safra_flete = fields.Float(
        string='Flete (IVA incluido)', digits=(12, 0),
        help='Valor que se cobra cuando el pedido es inferior al monto mínimo de Ajustes. Vacío: el valor '
             'por defecto de Ruta o Nacional de Ajustes.')
    safra_carrier_id = fields.Many2one('delivery.carrier', string='Transportadora asignada')
    safra_zona = fields.Char(string='Zona de despacho')


class SafraSystemDespacho(models.Model):
    _inherit = 'safra.system'

    def _default_despacho_regla(self):
        return self.env.ref('website_quotes_safra.despacho_regla_general', raise_if_not_found=False)

    despacho_dias_base = fields.Integer(
        string='Días base de fabricación', default=1,
        help='Paso 1 de la fecha tentativa: días de SAP hasta el corte menos 1.')
    despacho_regla_id = fields.Many2one(
        'safra.despacho.regla', string='Regla de despacho', default=_default_despacho_regla,
        help='Qué filas de «Adiciones por despacho» (paso 2) usa el sistema.')
    despacho_capacidad = fields.Integer(
        string='Capacidad diaria (unidades)',
        help='Solo con el modo de capacidad «Por producto» (Ajustes). Vacío: sin límite.')
    fabricacion_externa = fields.Boolean(
        string='Permite fabricación externa',
        help='El pedido de este sistema puede elegir un Destino de fabricación (maquila).')

    # Excel «Cálculo tiempo fabricación 4 pasos», hoja «1 Días base»: los
    # sistemas que no están aquí quedan con 1 día y regla General.
    _DESPACHO_EXCEL = {
        '65': (0, 'despacho_regla_general'),      # CENEFA PVC
        '51': (2, 'despacho_regla_general'),      # LAMA VINTAGE
        '56': (3, 'despacho_regla_general'),      # LIENZO
        '55': (2, 'despacho_regla_general'),      # VERTICAL IRREGULAR
        '01': (1, 'despacho_regla_enrollable'),   # ENROLLABLE
        '06': (1, 'despacho_regla_enrollable'),   # ENROLLABLE PREMIUM
        '64': (1, 'despacho_regla_fija'),         # ABRAZADERA CORTINA
    }

    @api.model
    def _sembrar_despacho_sistemas(self):
        """Una vez por base: días base y regla de despacho de cada sistema."""
        for system in self.sudo().with_context(active_test=False).search([]):
            dias, regla = self._DESPACHO_EXCEL.get(system.code, (1, 'despacho_regla_general'))
            regla = self.env.ref('website_quotes_safra.%s' % regla, raise_if_not_found=False)
            system.write({'despacho_dias_base': dias, 'despacho_regla_id': regla.id if regla else False})
        return True


class ResPartner(models.Model):
    _inherit = 'res.partner'

    safra_requiere_cartera = fields.Boolean(
        string='Requiere aprobación de cartera',
        help='Sus pedidos del cotizador esperan la aprobación de cartera antes de pasar a fabricación; la '
             'fecha tentativa se calcula de nuevo desde la aprobación.')


class SafraQuoteLineDespacho(models.Model):
    _inherit = 'safra.quote.line'

    despacho_fecha = fields.Date(string='Fecha de despacho de la línea', readonly=True, copy=False)
    despacho_dias = fields.Integer(string='Días hábiles', readonly=True, copy=False)
    despacho_detalle = fields.Char(string='Cálculo de la fecha', readonly=True, copy=False)
    empaque_sugerido = fields.Char(string='Empaque sugerido', readonly=True, copy=False)
    empaque_embalaje_id = fields.Many2one('safra.fabric.color', string='Embalaje de la línea',
                                          readonly=True, copy=False)

    # ------------------------------------------------------------ calendario
    @api.model
    def _despacho_calendario(self):
        """(es_habil, sumar_habiles). Domingos y festivos no se cuentan; el
        sábado es hábil salvo que Ajustes diga lo contrario."""
        festivos = set(self.env['safra.despacho.festivo'].sudo().search([]).mapped('fecha'))
        sabado = not self.env['ir.config_parameter'].sudo().get_param('safra.despacho_sabado_no_habil')

        def habil(dia):
            semana = dia.isoweekday()
            return semana != 7 and (sabado or semana != 6) and dia not in festivos

        def sumar(dia, dias):
            # Como WORKDAY.INTL del Excel: con 0 días, el mismo día.
            guarda = 0
            while dias > 0 and guarda < 1000:
                dia += dt.timedelta(days=1)
                guarda += 1
                if habil(dia):
                    dias -= 1
            return dia
        return habil, sumar

    @api.model
    def _hora_colombia(self, momento=None):
        """Fecha y hora local (sin zona) del momento UTC dado (por defecto, ahora)."""
        tz = pytz.timezone(self.env.company.partner_id.tz or 'America/Bogota')
        momento = momento or fields.Datetime.now()
        return pytz.utc.localize(momento).astimezone(tz).replace(tzinfo=None)

    # ------------------------------------------------------------ tipo de despacho
    @api.model
    def _despacho_info(self, lines_vals, pedido):
        """Secciones 3.1 y 3.3: tipo de despacho, cómo se entrega y si es
        reexpedición, con lo que trae el pedido (sin guardar)."""
        pedido = pedido or {}
        Param = self.env['ir.config_parameter'].sudo()
        pais = self.env['res.country'].sudo().browse(int(pedido.get('despacho_country_id') or 0)).exists()
        ciudad = self.env['res.city'].sudo().browse(int(pedido.get('despacho_city_id') or 0)).exists()
        recoge = bool(pedido.get('recoge_fabrica'))
        pais_codigo = pais.code or ''
        colombia = pais_codigo in ('', 'CO')
        ciudad_ruta = (Param.get_param('safra.despacho_ciudad_ruta') or '11001').strip()
        ancho_ruta = self._parametro('safra.despacho_ancho_ruta', 4.2)
        anchos = {n: float(v.get('width') or 0.0) for n, v in enumerate(lines_vals, start=1)}
        for numeros in self._grupos_secuencia(lines_vals).values():
            total = round(sum(anchos[n] for n in numeros), 3)
            for n in numeros:
                anchos[n] = max(anchos[n], total)
        ancho_max = max(anchos.values()) if anchos else 0.0
        bogota = bool(ciudad) and (ciudad.dian_code or '') == ciudad_ruta
        if recoge:
            modo = 'recoge'
        elif not colombia:
            modo = 'exportacion'
        elif bogota and ancho_max <= ancho_ruta + 1e-9:
            modo = 'ruta'
        else:
            modo = 'nacional'
        if pedido.get('safra_express'):
            tipo = '3'
        else:
            tipo = {'recoge': '2', 'exportacion': '5', 'ruta': '1', 'nacional': '4'}[modo]
        return {
            'tipo': tipo, 'tipo_nombre': dict(TIPOS_DESPACHO)[tipo], 'modo': modo,
            'modo_nombre': dict(MODOS_ENTREGA)[modo],
            'pais_codigo': pais_codigo, 'ciudad_codigo': ciudad.dian_code or '',
            'ciudad': ciudad, 'bogota': bogota, 'anchos': anchos, 'ancho_max': ancho_max,
            'ancho_ruta': ancho_ruta,
            'reexpedicion': bool(colombia and not recoge and ciudad and not ciudad.safra_destino_directo),
        }

    # ------------------------------------------------------------ fecha tentativa
    @api.model
    def _despacho_contextos(self, lines_vals, pedido):
        lines = [self.new({k: v for k, v in vals.items() if k in self._fields}) for vals in lines_vals]
        resumen = [line._resumen_regla(n) for n, line in enumerate(lines, start=1)]
        return {n: line._contexto_reglas(n, resumen, pedido) for n, line in enumerate(lines, start=1)}

    @api.model
    def _despacho_calcular(self, lines_vals, pedido, inicio=None, contextos=None, info=None):
        """Sección 3.2, pasos 1 a 4. `inicio`: fecha y hora UTC de ingreso
        (por defecto, ahora). Devuelve el tipo de despacho, la fecha de
        cada línea con su detalle, la del pedido (la mayor) y la máxima que
        puede pedir el cliente."""
        pedido = pedido or {}
        info = info or self._despacho_info(lines_vals, pedido)
        habil, sumar = self._despacho_calendario()
        local = self._hora_colombia(inicio)
        dia, minutos = local.date(), local.hour * 60 + local.minute
        if not habil(dia):
            # En domingo o festivo se toma como ingresado el siguiente día hábil a las 0:00.
            dia, minutos = sumar(dia, 1), 0
        semana = dia.isoweekday()
        # La exportación usa las filas de Nacional.
        modo = info['modo'] if info['modo'] in dict(MODOS) else 'nacional'
        Regla = self.env['safra.despacho.regla'].sudo()
        general = self.env.ref('website_quotes_safra.despacho_regla_general', raise_if_not_found=False) or Regla
        filas2 = self.env['safra.despacho.adicion'].sudo().search([])
        filas3 = self.env['safra.despacho.politica'].sudo().search([])
        minimo = int(self._parametro('safra.despacho_minimo_dias', 0))
        empaques = self.env['safra.despacho.empaque'].sudo().search([])
        if contextos is None and lines_vals and (filas3 or empaques):
            contextos = self._despacho_contextos(lines_vals, pedido)
        contextos = contextos or {}
        System = self.env['safra.system'].sudo()
        lineas = {}
        for n, vals in enumerate(lines_vals, start=1):
            system = System.browse(int(vals.get('system_id') or 0)).exists()
            regla = system.despacho_regla_id or general
            base = system.despacho_dias_base if system else 0
            fila2 = next((f for f in filas2 if f._cubre(modo, regla, semana, minutos)), None)
            paso2 = fila2.dias if fila2 else 0
            ctx = dict(contextos.get(n) or {})
            ctx.update({
                'motorizado': bool(ctx.get('con_motor')),
                'estampado': bool(ctx.get('design_print') or vals.get('custom_design')),
                'express': bool(pedido.get('safra_express')),
                'modo': modo, 'tipo_despacho': int(info['tipo']),
                'hora': minutos / 60.0, 'dia': semana, 'regla': regla.name or '',
                'dias_base': base, 'dias_despacho': paso2,
                'ancho_despacho': info['anchos'].get(n, 0.0),
            })
            notas = []

            def aplica(fila):
                if regla in fila.regla_excluida_ids:
                    return False
                if fila.system_ids and system not in fila.system_ids:
                    return False
                if not _minutos(fila.hora_desde) <= minutos <= _minutos(fila.hora_hasta):
                    return False
                if not (fila.condicion or '').strip():
                    return True
                try:
                    valor, _vars = evaluar_formula(fila.condicion, ctx)
                except Exception as e:  # noqa: BLE001 — una condición mal escrita no rompe el portal
                    notas.append('error en «%s»: %s' % (fila.name, str(e.args[0] if e.args else e)[:120]))
                    return False
                return bool(valor)

            # Primero los que suman (dan los días previos), luego los que restan.
            suman = [f for f in filas3 if f.dias >= 0 and aplica(f)]
            ctx['dias_previos'] = base + paso2 + sum(f.dias for f in suman)
            restan = [f for f in filas3 if f.dias < 0 and aplica(f)]
            aplicadas = suman + restan
            reemplazadas = {f.reemplaza_id.id for f in aplicadas if f.reemplaza_id}
            aplicadas = [f for f in aplicadas if f.id not in reemplazadas]
            paso3 = sum(f.dias for f in aplicadas)
            dias = max(minimo, base + paso2 + paso3)
            fecha = sumar(dia, dias)
            detalle = 'Base %s (%s) + despacho %s%s + política %s%s = %s días hábiles' % (
                base, regla.name or '-', paso2, '' if fila2 else ' (sin fila)', paso3,
                ' [%s]' % ', '.join('%s %+d' % (f.name, f.dias) for f in aplicadas) if aplicadas else '',
                dias)
            if notas:
                detalle += ' · ' + '; '.join(notas)
            # Sección 3.4: empaque sugerido de la línea.
            empaque = next((e for e in empaques if self._empaque_cumple(e, system, modo, ctx)), None)
            lineas[n] = {'base': base, 'despacho': paso2, 'politica': paso3, 'dias': dias, 'fecha': fecha,
                         'detalle': detalle, 'regla': regla.name or '',
                         'empaque': empaque.empaque if empaque else '',
                         'embalaje_id': empaque.embalaje_id.id if empaque else False}
        fecha = max((l['fecha'] for l in lineas.values()), default=False)
        dias_cliente = int(self._parametro('safra.despacho_dias_cliente', 3))
        return dict(info, inicio=dia, hora=_hhmm(minutos), dia_semana=NOMBRE_DIA[str(semana)],
                    lineas=lineas, fecha=fecha, maxima=sumar(fecha, dias_cliente) if fecha else False,
                    dias_cliente=dias_cliente)

    @api.model
    def _empaque_cumple(self, empaque, system, modo, ctx):
        # `modo`: ruta, recoge o nacional (la exportación llega como nacional).
        if not empaque['modo_%s' % modo]:
            return False
        if empaque.system_ids and system not in empaque.system_ids:
            return False
        if not (empaque.condicion or '').strip():
            return True
        try:
            valor, _vars = evaluar_formula(empaque.condicion, ctx)
        except Exception:  # noqa: BLE001
            _logger.warning('Empaque sugerido %s: error en la condición', empaque.name, exc_info=True)
            return False
        return bool(valor)

    @api.model
    def _despacho_flete(self, info, pedido, total, reexpedicion_flete=None):
        """Sección 3.5: {'aplica', 'valor' (None = sujeto a valoración),
        'texto'}. `total`: valor del pedido antes de IVA."""
        if info['modo'] in ('recoge', 'exportacion') or not info['ciudad']:
            return {'aplica': False, 'valor': 0.0, 'texto': ''}
        if info['reexpedicion']:
            # Siempre se cobra; el valor lo fija quien autoriza la reexpedición.
            return {'aplica': True, 'valor': reexpedicion_flete or None,
                    'texto': 'Flete RE-EXPEDICIÓN'}
        minimo = self._parametro('safra.flete_minimo', 200000)
        if (total or 0.0) >= minimo:
            return {'aplica': False, 'valor': 0.0, 'texto': ''}
        valor = info['ciudad'].safra_flete or self._parametro(
            'safra.flete_ruta' if info['modo'] == 'ruta' else 'safra.flete_nacional',
            20000 if info['modo'] == 'ruta' else 25000)
        return {'aplica': True, 'valor': valor,
                'texto': 'Flete %s' % ('RUTA' if info['modo'] == 'ruta' else 'NACIONAL')}


class SafraQuoteDespacho(models.Model):
    _inherit = 'safra.quote'

    tipo_despacho = fields.Selection(TIPOS_DESPACHO, string='Tipo de despacho', readonly=True, copy=False,
                                     tracking=True)
    despacho_modo = fields.Selection(MODOS_ENTREGA, string='Se entrega como', readonly=True, copy=False)
    despacho_fecha_cliente = fields.Date(
        string='Fecha solicitada por el cliente', tracking=True,
        help='El cliente puede mover la fecha tentativa hasta los días hábiles de Ajustes.')
    despacho_fecha_maxima = fields.Date(string='Fecha máxima que puede pedir el cliente', readonly=True,
                                        copy=False)
    despacho_inicio = fields.Datetime(string='Inicio del cálculo', readonly=True, copy=False,
                                      help='Fecha y hora desde la que se calculó la fecha tentativa: el envío '
                                           'del pedido o la aprobación de cartera.')
    despacho_detalle = fields.Text(string='Cálculo de la fecha', readonly=True, copy=False)
    despacho_zona = fields.Selection([('sur', 'Sur'), ('norte', 'Norte')], string='Zona de ruta',
                                     tracking=True, help='Bogotá: zona del rutero según la dirección.')
    carrier_id = fields.Many2one('delivery.carrier', string='Transportadora', tracking=True)
    reexpedicion = fields.Boolean(string='Reexpedición', readonly=True, copy=False)
    reexpedicion_estado = fields.Selection(
        [('pendiente', 'Pendiente autorización'), ('autorizada', 'Autorizada'), ('rechazada', 'Rechazada')],
        string='Autorización de reexpedición', readonly=True, copy=False, tracking=True)
    reexpedicion_city_id = fields.Many2one('res.city', string='Ciudad autorizada', readonly=True, copy=False)
    reexpedicion_flete = fields.Float(string='Flete de reexpedición (IVA incluido)', digits=(12, 0),
                                      readonly=True, copy=False, tracking=True)
    reexpedicion_comentario = fields.Text(string='Comentario de despachos', readonly=True, copy=False)
    flete_opcion = fields.Selection(FLETE_OPCIONES, string='Flete', default='facturar', tracking=True)
    flete_aplica = fields.Boolean(string='Cobra flete', readonly=True, copy=False)
    flete_valor = fields.Float(string='Valor del flete (IVA incluido)', digits=(12, 0), readonly=True,
                               copy=False)
    express_total = fields.Float(string='Total Safra Express', digits=(12, 0),
                                 compute='_compute_express_total', store=True)
    destino_fabricacion_id = fields.Many2one('safra.maquilador', string='Destino fabricación', tracking=True,
                                             help='Vacío: planta principal de SAFRA.')
    maquila_tela = fields.Selection(MAQUILA_OPCIONES, string='Tela (maquila)', default='safra')
    maquila_perfileria = fields.Selection(MAQUILA_OPCIONES, string='Perfilería (maquila)', default='safra')
    maquila_accesorios = fields.Selection(MAQUILA_OPCIONES, string='Accesorios (maquila)', default='safra')
    cartera_estado = fields.Selection([('pendiente', 'Pendiente'), ('aprobada', 'Aprobada')],
                                      string='Aprobación de cartera', readonly=True, copy=False, tracking=True)
    cartera_aprobada_el = fields.Datetime(string='Aprobada por cartera el', readonly=True, copy=False)
    cartera_aprobada_por = fields.Many2one('res.users', string='Aprobada por', readonly=True, copy=False)

    @api.depends('safra_express', 'line_ids.price_total')
    def _compute_express_total(self):
        Line = self.env['safra.quote.line']
        pct = Line._parametro('safra.express_pct', 15)
        for quote in self:
            total = sum(quote.line_ids.mapped('price_total'))
            quote.express_total = round(total - total / (1 + pct / 100.0)) if quote.safra_express else 0.0

    # ------------------------------------------------------------ cálculo
    def _lineas_despacho(self):
        self.ensure_one()
        return [l.copy_data()[0] for l in self.line_ids.sorted('sequence')]

    def _actualizar_despacho(self, inicio=None, capacidad=False):
        """Calcula y guarda el tipo de despacho, la fecha tentativa (y la de
        cada línea), el empaque sugerido y el flete. `inicio`: UTC."""
        Line = self.env['safra.quote.line'].sudo()
        for quote in self:
            lines = quote.line_ids.sorted('sequence')
            if not lines:
                continue
            pedido = quote._datos_pedido()
            inicio_q = inicio or fields.Datetime.now()
            res = Line._despacho_calcular(quote._lineas_despacho(), pedido, inicio=inicio_q)
            if capacidad:
                quote._aplicar_capacidad(res, lines)
            embalaje = quote.embalaje_ids[:1]
            for n, line in enumerate(lines, start=1):
                datos = res['lineas'].get(n) or {}
                line.write({
                    'despacho_fecha': datos.get('fecha') or False,
                    'despacho_dias': datos.get('dias') or 0,
                    'despacho_detalle': datos.get('detalle') or False,
                    # Si el pedido tiene Embalaje, prevalece sobre el empaque sugerido.
                    'empaque_sugerido': embalaje._portal_label() if embalaje else (datos.get('empaque') or False),
                    'empaque_embalaje_id': embalaje.id if embalaje else (datos.get('embalaje_id') or False),
                })
            fecha = res['fecha']
            _habil, sumar = Line._despacho_calendario()
            flete = Line._despacho_flete(
                res, pedido, quote.amount_total,
                quote.reexpedicion_flete if quote.reexpedicion_estado == 'autorizada' else None)
            vals = {
                'tipo_despacho': res['tipo'], 'despacho_modo': res['modo'], 'reexpedicion': res['reexpedicion'],
                'despacho_fecha': fecha,
                'despacho_fecha_maxima': sumar(fecha, res['dias_cliente']) if fecha else False,
                'despacho_inicio': inicio_q,
                'despacho_detalle': 'Ingreso: %s %s %s (%s)\n%s' % (
                    res['dia_semana'], _fecha_txt(res['inicio']), res['hora'], res['modo_nombre'],
                    '\n'.join('Persiana %d: %s → %s' % (n, d['detalle'], _fecha_txt(
                        lines[n - 1].despacho_fecha)) for n, d in sorted(res['lineas'].items()))),
                'flete_aplica': flete['aplica'], 'flete_valor': flete['valor'] or 0.0,
            }
            if res['ciudad'].safra_carrier_id and not quote.carrier_id:
                vals['carrier_id'] = res['ciudad'].safra_carrier_id.id
            quote.write(vals)

    def _aplicar_capacidad(self, res, lines):
        """Validación 2 del paso 4: las líneas que pasan la capacidad diaria
        (las que ingresaron de últimas) van al siguiente día hábil en que se
        puedan producir. Cambia la fecha de cada línea en `res`."""
        self.ensure_one()
        Line = self.env['safra.quote.line'].sudo()
        cap = int(Line._parametro('safra.capacidad_diaria', 0))
        modo = self.env['ir.config_parameter'].sudo().get_param('safra.capacidad_modo') or 'planta'
        if modo == 'planta' and cap <= 0:
            return
        _habil, sumar = Line._despacho_calendario()
        propias = {}
        for n, line in enumerate(lines, start=1):
            datos = res['lineas'].get(n)
            if not datos or not datos.get('fecha'):
                continue
            limite = cap if modo == 'planta' else line.system_id.despacho_capacidad
            if limite <= 0:
                continue
            cantidad = line.quantity or 1
            fecha = datos['fecha']
            for _i in range(366):
                dominio = [('quote_id.state', '=', 'confirmed'), ('quote_id', '!=', self.id),
                           ('despacho_fecha', '=', fecha)]
                if modo != 'planta':
                    dominio.append(('system_id', '=', line.system_id.id))
                usadas = sum(Line.search(dominio).mapped('quantity'))
                clave = (fecha, line.system_id.id if modo != 'planta' else 0)
                if usadas + propias.get(clave, 0) + cantidad <= limite or cantidad > limite:
                    break
                fecha = sumar(fecha, 1)
            clave = (fecha, line.system_id.id if modo != 'planta' else 0)
            propias[clave] = propias.get(clave, 0) + cantidad
            if fecha != datos['fecha']:
                datos['detalle'] += ' · capacidad de planta: pasa al %s' % _fecha_txt(fecha)
                datos['fecha'] = fecha
        if res['lineas']:
            res['fecha'] = max(d['fecha'] for d in res['lineas'].values() if d.get('fecha'))

    def _fecha_despacho_final(self):
        """La que va al pedido de venta: la calculada o la que pidió el cliente, la mayor."""
        self.ensure_one()
        fechas = [f for f in (self.despacho_fecha, self.despacho_fecha_cliente) if f]
        return max(fechas) if fechas else False

    # ------------------------------------------------------------ reexpedición
    def _pedir_reexpedicion(self):
        """Sección 3.3: al finalizar, el pedido a una ciudad sin destino
        directo queda pendiente de la autorización de despachos (con
        actividad). Si cambia la ciudad, la autorización se pierde."""
        grupo = self.env.ref('website_quotes_safra.group_safra_reexpedicion', raise_if_not_found=False)
        for quote in self:
            if not quote.reexpedicion:
                if quote.reexpedicion_estado:
                    quote.write({'reexpedicion_estado': False, 'reexpedicion_city_id': False,
                                 'reexpedicion_flete': 0.0})
                    quote._cerrar_actividades_reexpedicion('Ya no es reexpedición')
                continue
            if quote.reexpedicion_estado and quote.reexpedicion_city_id == quote.despacho_city_id:
                continue
            perdida = quote.reexpedicion_estado == 'autorizada'
            quote.write({'reexpedicion_estado': 'pendiente', 'reexpedicion_city_id': quote.despacho_city_id.id,
                         'reexpedicion_flete': 0.0, 'reexpedicion_comentario': False,
                         'flete_valor': 0.0})
            quote.message_post(body=Markup('<p>%s</p>') % (
                'La ciudad cambió: la autorización de reexpedición anterior se pierde y se pide una nueva '
                '(%s).' % quote.despacho_city_id.display_name if perdida else
                'Pedido de reexpedición a %s: queda pendiente de la autorización de despachos (flete en '
                'cero).' % quote.despacho_city_id.display_name))
            for user in (grupo.user_ids if grupo else []):
                quote.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=user.id,
                    summary='Autorizar reexpedición',
                    note='El pedido %s va a %s, que no es destino directo: revise los productos con el asesor '
                         'y autorice (con el valor del flete) o rechace la reexpedición.'
                         % (quote.name, quote.despacho_city_id.display_name))

    def _cerrar_actividades_reexpedicion(self, nota):
        self.activity_ids.filtered(lambda a: a.summary == 'Autorizar reexpedición').action_feedback(
            feedback=nota)

    def _revisar_grupo_reexpedicion(self):
        if not self.env.user.has_group('website_quotes_safra.group_safra_reexpedicion'):
            raise UserError('Solo quien tiene el permiso «Cotizador Safra: Autorizar reexpedición» puede '
                            'autorizar o rechazar la reexpedición.')

    def action_reexpedicion(self):
        self.ensure_one()
        self._revisar_grupo_reexpedicion()
        decision = self.env.context.get('decision') or 'autorizar'
        return {
            'type': 'ir.actions.act_window',
            'name': 'Autorizar reexpedición' if decision == 'autorizar' else 'Rechazar reexpedición',
            'res_model': 'safra.quote.reexpedicion', 'view_mode': 'form', 'target': 'new',
            'context': {'default_quote_id': self.id, 'default_decision': decision},
        }

    def _bloqueo_despacho(self):
        """Mensaje si el pedido no se puede confirmar por despacho (reexpedición sin autorizar)."""
        self.ensure_one()
        if self.reexpedicion and self.reexpedicion_estado == 'rechazada':
            return ('Despachos rechazó la reexpedición a %s: el pedido no se puede confirmar. %s'
                    % (self.despacho_city_id.display_name, self.reexpedicion_comentario or '')).strip()
        if self.reexpedicion and self.reexpedicion_estado != 'autorizada':
            return ('El pedido es reexpedición (%s) y espera la autorización de despachos.'
                    % self.despacho_city_id.display_name)
        return ''

    # ------------------------------------------------------------ cartera
    def _requiere_cartera(self):
        self.ensure_one()
        return bool(self.partner_id.commercial_partner_id.safra_requiere_cartera
                    or self.partner_id.safra_requiere_cartera) and self.cartera_estado != 'aprobada'

    def _pedir_cartera(self):
        """El cliente confirma y el pedido espera a cartera (sin pedido de venta)."""
        grupo = self.env.ref('website_quotes_safra.group_safra_cartera', raise_if_not_found=False)
        for quote in self:
            quote.write({'state': 'pending_cartera', 'cartera_estado': 'pendiente'})
            quote._actualizar_despacho()
            quote.message_post(body='Pedido confirmado por el cliente: espera la aprobación de cartera para '
                                    'pasar a fabricación.')
            for user in (grupo.user_ids if grupo else []):
                quote.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=user.id, summary='Aprobar cartera',
                    note='El pedido %s de %s espera la aprobación de cartera para pasar a fabricación.'
                         % (quote.name, quote.partner_id.display_name))

    def action_aprobar_cartera(self):
        if not self.env.user.has_group('website_quotes_safra.group_safra_cartera'):
            raise UserError('Solo quien tiene el permiso «Cotizador Safra: Aprobar cartera» puede aprobar '
                            'la cartera del pedido.')
        for quote in self.filtered(lambda q: q.state == 'pending_cartera'):
            ahora = fields.Datetime.now()
            quote.write({'cartera_estado': 'aprobada', 'cartera_aprobada_el': ahora,
                         'cartera_aprobada_por': self.env.user.id, 'state': 'draft'})
            quote.activity_ids.filtered(lambda a: a.summary == 'Aprobar cartera').action_feedback(
                feedback='Aprobado')
            quote.message_post(body='Cartera aprobó el pedido: la fecha tentativa se calcula desde la '
                                    'aprobación.')
            quote.action_confirm()

    # ------------------------------------------------------------ confirmación
    def _confirmar_despacho(self):
        """Al confirmar: la fecha se calcula desde el envío (o la aprobación
        de cartera), con la capacidad de planta."""
        for quote in self:
            quote._actualizar_despacho(inicio=quote.cartera_aprobada_el or fields.Datetime.now(),
                                       capacidad=True)

    def _vals_despacho_venta(self):
        """Lo del despacho que va al pedido de venta."""
        self.ensure_one()
        vals = {}
        fecha = self._fecha_despacho_final()
        if fecha:
            # 5:00 p. m. de Colombia, guardada en UTC.
            tz = pytz.timezone(self.env.company.partner_id.tz or 'America/Bogota')
            vals['commitment_date'] = tz.localize(dt.datetime.combine(fecha, dt.time(17, 0))).astimezone(
                pytz.utc).replace(tzinfo=None)
        if self.carrier_id and self.despacho_modo in ('ruta', 'nacional'):
            vals['carrier_id'] = self.carrier_id.id
        return vals

    def _linea_flete_venta(self):
        """Sección 3.5: «Facturar flete» agrega el servicio de flete al
        pedido de venta (el valor incluye IVA)."""
        self.ensure_one()
        if not self.flete_aplica or self.flete_opcion != 'facturar' or not self.flete_valor:
            return []
        producto = self.env['product.product'].sudo().browse(
            int(self.env['ir.config_parameter'].sudo().get_param('safra.flete_producto') or 0)).exists()
        if not producto:
            self.message_post(body='El pedido cobra flete pero no hay producto de flete en Ajustes: agréguelo '
                                   'a mano al pedido de venta.')
            return []
        impuestos = producto.taxes_id.filtered(lambda t: t.company_id in (self.env.company, False)
                                               and t.amount_type == 'percent' and not t.price_include)
        base = self.flete_valor / (1 + sum(impuestos.mapped('amount')) / 100.0)
        nombre = 'Flete %s - %s' % ('reexpedición' if self.reexpedicion else
                                    dict(MODOS_ENTREGA).get(self.despacho_modo, ''),
                                    self.despacho_city_id.display_name or '')
        return [(0, 0, {'product_id': producto.id, 'name': nombre, 'product_uom_qty': 1,
                        'price_unit': round(base, 2)})]


class ResConfigSettingsDespacho(models.TransientModel):
    """Ajustes › Cotizador Safra › Despacho y flete."""
    _inherit = 'res.config.settings'

    safra_despacho_minimo_dias = fields.Integer(
        string='Mínimo de días hábiles', config_parameter='safra.despacho_minimo_dias', default=0,
        help='Límite inferior de los días de cada persiana. 0 permite despachar el mismo día.')
    safra_despacho_dias_cliente = fields.Integer(
        string='Días hábiles que el cliente puede mover la fecha', config_parameter='safra.despacho_dias_cliente',
        default=3)
    safra_despacho_sabado_no_habil = fields.Boolean(
        string='El sábado no es hábil', config_parameter='safra.despacho_sabado_no_habil',
        help='Sin marcar, el sábado cuenta como día hábil (domingos y festivos nunca cuentan).')
    safra_despacho_ciudad_ruta = fields.Char(
        string='Código DANE de la ciudad de Ruta', config_parameter='safra.despacho_ciudad_ruta', default='11001',
        help='Los pedidos a esta ciudad van por Ruta (Bogotá: 11001).')
    safra_despacho_ancho_ruta = fields.Float(
        string='Ancho máximo de Ruta (m)', config_parameter='safra.despacho_ancho_ruta', default=4.2,
        help='Una persiana o un ambiente de mismo cabezal más ancho va como Nacional.')
    safra_flete_minimo = fields.Float(
        string='Monto mínimo sin flete (antes de IVA)', config_parameter='safra.flete_minimo', default=200000,
        digits=(12, 0))
    safra_flete_ruta = fields.Float(string='Flete Ruta (IVA incluido)', config_parameter='safra.flete_ruta',
                                    default=20000, digits=(12, 0))
    safra_flete_nacional = fields.Float(string='Flete Nacional (IVA incluido)',
                                        config_parameter='safra.flete_nacional', default=25000, digits=(12, 0))
    safra_flete_producto_id = fields.Many2one(
        'product.product', string='Producto de flete', config_parameter='safra.flete_producto',
        domain=[('type', '=', 'service')],
        help='Servicio que se agrega al pedido de venta con «Facturar flete». Sin producto, las facturas no se '
             'revisan.')
    safra_capacidad_diaria = fields.Integer(
        string='Capacidad diaria de planta (unidades)', config_parameter='safra.capacidad_diaria', default=0,
        help='0: sin límite. Con «Por producto», cada sistema tiene la suya en su ficha.')
    safra_capacidad_modo = fields.Selection(
        [('planta', 'Toda la planta'), ('producto', 'Por producto')], string='Capacidad por',
        config_parameter='safra.capacidad_modo', default='planta')


class SafraQuoteReexpedicion(models.TransientModel):
    _name = 'safra.quote.reexpedicion'
    _description = 'Autorizar o rechazar la reexpedición'

    quote_id = fields.Many2one('safra.quote', string='Cotización', required=True)
    decision = fields.Selection([('autorizar', 'Autorizar'), ('rechazar', 'Rechazar')], required=True,
                                default='autorizar')
    ciudad = fields.Char(related='quote_id.despacho_city_id.display_name', string='Ciudad')
    flete = fields.Float(string='Valor del flete (IVA incluido)', digits=(12, 0),
                         help='Se cobra sin importar el monto del pedido.')
    destino_directo = fields.Boolean(
        string='Marcar la ciudad como destino directo',
        help='Los pedidos siguientes a esta ciudad ya no serán reexpedición.')
    comentario = fields.Text(string='Comentario')

    def action_aplicar(self):
        self.ensure_one()
        quote = self.quote_id
        quote._revisar_grupo_reexpedicion()
        if quote.reexpedicion_estado != 'pendiente':
            raise UserError('La reexpedición de este pedido no está pendiente de autorización.')
        if self.decision == 'autorizar':
            if self.flete <= 0:
                raise UserError('Escriba el valor del flete de la reexpedición.')
            quote.write({'reexpedicion_estado': 'autorizada', 'reexpedicion_flete': self.flete,
                         'reexpedicion_comentario': self.comentario or False,
                         'flete_aplica': True, 'flete_valor': self.flete})
            if self.destino_directo and quote.despacho_city_id:
                quote.despacho_city_id.sudo().safra_destino_directo = True
            quote.message_post(body=Markup(
                '<p>Despachos autorizó la reexpedición a %s con flete de $ %s (IVA incluido).%s%s</p>') % (
                quote.despacho_city_id.display_name, '{:,.0f}'.format(self.flete).replace(',', '.'),
                ' La ciudad queda como destino directo.' if self.destino_directo else '',
                Markup('<br/>%s') % self.comentario if self.comentario else ''))
            quote._cerrar_actividades_reexpedicion('Autorizada')
        else:
            if not (self.comentario or '').strip():
                raise UserError('Escriba el motivo del rechazo.')
            quote.write({'reexpedicion_estado': 'rechazada', 'reexpedicion_comentario': self.comentario})
            quote.message_post(body='Despachos rechazó la reexpedición a %s: %s' % (
                quote.despacho_city_id.display_name, self.comentario))
            quote._cerrar_actividades_reexpedicion('Rechazada: %s' % self.comentario)
        quote._update_design_state()
        return {'type': 'ir.actions.act_window_close'}


class SaleOrderDespacho(models.Model):
    _inherit = 'sale.order'

    safra_tipo_despacho = fields.Selection(related='safra_quote_id.tipo_despacho', string='Tipo de despacho',
                                           store=True)
    safra_flete_opcion = fields.Selection(related='safra_quote_id.flete_opcion', string='Flete (cotizador)')
    safra_reexpedicion = fields.Boolean(related='safra_quote_id.reexpedicion', string='Reexpedición')
    safra_despacho_zona = fields.Selection(related='safra_quote_id.despacho_zona', string='Zona de ruta')


class AccountMoveFlete(models.Model):
    """Sección 3.5: toda factura del cotizador inferior al monto mínimo
    (antes de IVA) debe llevar el flete, salvo «Flete contra entrega». La
    reexpedición lo lleva siempre."""
    _inherit = 'account.move'

    def _post(self, soft=True):
        self._revisar_flete_safra()
        return super()._post(soft=soft)

    def _revisar_flete_safra(self):
        Param = self.env['ir.config_parameter'].sudo()
        producto = int(Param.get_param('safra.flete_producto') or 0)
        if not producto:
            return
        minimo = self.env['safra.quote.line']._parametro('safra.flete_minimo', 200000)
        for move in self.filtered(lambda m: m.move_type == 'out_invoice'):
            ordenes = move.invoice_line_ids.sale_line_ids.order_id.filtered('safra_quote_id')
            cotizaciones = ordenes.safra_quote_id.filtered(lambda q: q.despacho_modo in ('ruta', 'nacional'))
            if not cotizaciones or any(q.flete_opcion == 'contra_entrega' for q in cotizaciones):
                continue
            if producto in move.invoice_line_ids.product_id.ids:
                continue
            reexpedicion = cotizaciones.filtered('reexpedicion')
            if reexpedicion or move.amount_untaxed < minimo:
                raise UserError(
                    'La factura %s es de pedidos del cotizador (%s) y no lleva el flete: %s. Agregue el '
                    'producto de flete o use «Flete contra entrega» en el pedido.' % (
                        move.name or '', ', '.join(cotizaciones.mapped('name')),
                        'la reexpedición siempre cobra flete' if reexpedicion else
                        'es inferior a $ %s antes de IVA' % '{:,.0f}'.format(minimo).replace(',', '.')))
