# -*- coding: utf-8 -*-
"""Flujo después de confirmar el pedido (Safra, 17-dic, documento
«Especificación campos despacho portal Odoo», sección 4).

- Empaque: las persianas se empacan en cajas (paquetes nativos) y cada caja
  lleva la etiqueta de despacho y el estante donde queda.
- Lío: si la transportadora va en lío, las cajas del mismo destino se
  agrupan; mientras no se arme, la entrega queda «Pendiente armar lío».
- Rutero: lote de entregas listas de una transportadora; confirma la salida
  (valida las entregas) e imprime el rutero.
- Guía: una por lío (mismo cliente, dirección, ciudad y transportadora).
  Coordinadora la genera por API; las demás se registran a mano.
- Entrega: entregado o devuelto por entrega; al cerrar el rutero, lo no
  marcado queda entregado. El distribuidor ve el estado y la guía en el
  portal.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError

from .safra_despacho import MODOS_ENTREGA

GUIAS = [('api', 'Automática por API'), ('manual', 'Se registra la guía de la transportadora'),
         ('no', 'No aplica')]
ZONAS = [('sur', 'Sur'), ('norte', 'Norte')]
ESTADOS_DESPACHO = [
    ('fabricacion', 'En fabricación'),
    ('empaque', 'Pendiente empaque'),
    ('lio', 'Pendiente armar lío'),
    ('listo', 'Listo para despachar'),
    ('rutero', 'En rutero'),
    ('despachado', 'Despachado'),
    ('entregado', 'Entregado'),
    ('devuelto', 'Devuelto'),
    ('cancelado', 'Cancelado'),
]


class DeliveryCarrierSafra(models.Model):
    """Transportadoras de referencia (sección 4.1)."""
    _inherit = 'delivery.carrier'

    safra_modo = fields.Selection(MODOS_ENTREGA, string='Tipo de despacho',
                                  help='Con qué tipo de despacho del cotizador se usa esta transportadora.')
    safra_zona = fields.Selection(ZONAS, string='Zona de ruta',
                                  help='Ruta Bogotá: la transportadora de los pedidos de esta zona.')
    safra_lio = fields.Boolean(string='Va en lío',
                               help='Las cajas del mismo destino se agrupan en un lío antes de despachar.')
    safra_guia = fields.Selection(GUIAS, string='Guía', default='no',
                                  help='Automática: Odoo la genera por API (Coordinadora). Manual: se registra el '
                                       'número que entrega la transportadora. Ambas son obligatorias antes de '
                                       'confirmar la salida del rutero.')


class SafraLio(models.Model):
    """Lío: cajas del mismo cliente, dirección, ciudad y transportadora que
    viajan juntas con una sola guía."""
    _name = 'safra.lio'
    _description = 'Lío de despacho'
    _inherit = ['mail.thread']
    _order = 'id desc'

    name = fields.Char(string='Lío', required=True, readonly=True, copy=False, default='/')
    carrier_id = fields.Many2one('delivery.carrier', string='Transportadora', required=True, readonly=True)
    partner_id = fields.Many2one('res.partner', string='Destinatario', required=True, readonly=True)
    cliente_id = fields.Many2one('res.partner', string='Cliente', related='partner_id.commercial_partner_id',
                                 store=True)
    city_id = fields.Many2one('res.city', string='Ciudad', readonly=True)
    direccion = fields.Char(string='Dirección', readonly=True)
    picking_ids = fields.One2many('stock.picking', 'safra_lio_id', string='Entregas', readonly=True)
    package_ids = fields.Many2many('stock.package', string='Cajas', compute='_compute_cajas')
    bultos = fields.Integer(string='Número de cajas', compute='_compute_cajas')
    estante = fields.Char(string='Estante', tracking=True, help='Dónde queda el lío mientras sale.')
    guia = fields.Char(string='Guía', compute='_compute_guia', inverse='_inverse_guia',
                       help='Una guía por lío. Coordinadora: «Generar guía». Las demás: el número que entrega la '
                            'transportadora.')
    safra_guia = fields.Selection(related='carrier_id.safra_guia', string='Tipo de guía')
    delivery_type = fields.Selection(related='carrier_id.delivery_type')
    despachado = fields.Boolean(string='Despachado', compute='_compute_despachado', store=True)
    company_id = fields.Many2one('res.company', default=lambda self: self.env.company, required=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('safra.lio') or '/'
        return super().create(vals_list)

    @api.depends('picking_ids.move_line_ids.result_package_id')
    def _compute_cajas(self):
        for lio in self:
            cajas = lio.picking_ids.move_line_ids.result_package_id
            lio.package_ids = cajas
            lio.bultos = len(cajas)

    @api.depends('picking_ids.carrier_tracking_ref')
    def _compute_guia(self):
        for lio in self:
            lio.guia = next((p.carrier_tracking_ref for p in lio.picking_ids if p.carrier_tracking_ref), False)

    def _inverse_guia(self):
        for lio in self:
            if lio.carrier_id.safra_guia == 'api' and lio.guia:
                raise UserError('La guía de %s la genera Coordinadora: use «Generar guía».' % lio.carrier_id.name)
            lio.picking_ids.write({'carrier_tracking_ref': lio.guia or False})

    @api.depends('picking_ids.state')
    def _compute_despachado(self):
        for lio in self:
            lio.despachado = bool(lio.picking_ids) and all(p.state in ('done', 'cancel') for p in lio.picking_ids)

    def _clave(self):
        self.ensure_one()
        return (self.carrier_id.id, self.partner_id.commercial_partner_id.id,
                (self.direccion or '').strip().lower(), self.city_id.id)

    def action_generar_guia(self):
        self.ensure_one()
        pendientes = self.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel'))
        if not pendientes:
            raise UserError('El lío %s no tiene entregas por despachar.' % self.name)
        if self.guia:
            raise UserError('El lío %s ya tiene la guía %s.' % (self.name, self.guia))
        return self.env['stock.picking']._coordinadora_aviso(*pendientes[:1]._coordinadora_generar())

    def action_ver_entregas(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'stock.picking',
            'view_mode': 'list,form', 'domain': [('safra_lio_id', '=', self.id)],
        }

    def action_imprimir_etiquetas(self):
        cajas = self.package_ids
        if not cajas:
            raise UserError('El lío no tiene cajas empacadas.')
        return self.env.ref('website_quotes_safra.action_report_safra_etiqueta_caja').report_action(cajas)


class StockPackageSafra(models.Model):
    _inherit = 'stock.package'

    safra_estante = fields.Char(string='Estante', help='Dónde se ubica la caja después del empaque.')

    def _safra_etiqueta(self):
        """Datos de la etiqueta de despacho de la caja."""
        self.ensure_one()
        lineas = self.env['stock.move.line'].search([('result_package_id', '=', self.id)])
        picking = lineas.picking_id[:1]
        venta = picking.sale_id
        quote = venta.safra_quote_id if venta else self.env['safra.quote']
        cajas = picking.move_line_ids.result_package_id.sorted('id')
        if picking.safra_lio_id:
            cajas = picking.safra_lio_id.package_ids.sorted('id')
        destino = picking.partner_id
        persianas = []
        for ml in lineas:
            linea_venta = ml.move_id.sale_line_id
            persiana = linea_venta.safra_quote_line_id if 'safra_quote_line_id' in linea_venta._fields else False
            persianas.append({
                'nombre': (linea_venta.name or ml.product_id.display_name or '').split('\n')[0],
                'cantidad': ml.quantity,
                'empaque': persiana.empaque_sugerido if persiana else '',
            })
        return {
            'caja': self,
            'numero': (list(cajas.ids).index(self.id) + 1) if self.id in cajas.ids else 1,
            'total': len(cajas) or 1,
            'picking': picking,
            'venta': venta,
            'quote': quote,
            'cliente': destino.commercial_partner_id,
            'destinatario': (quote.despacho_destinatario if quote else '') or destino.name,
            'direccion': ' '.join(filter(None, [destino.street, destino.street2])),
            'ciudad': ', '.join(filter(None, [destino.city_id.name or destino.city, destino.state_id.name,
                                              destino.country_id.name])),
            'telefono': destino.phone or destino.commercial_partner_id.phone or '',
            'tipo': dict(self.env['safra.quote']._fields['tipo_despacho'].selection).get(
                quote.tipo_despacho, '') if quote else '',
            'transportadora': picking.carrier_id.name or '',
            'lio': picking.safra_lio_id.name or '',
            'guia': picking.carrier_tracking_ref or '',
            'persianas': persianas,
        }


class StockPickingSafra(models.Model):
    _inherit = 'stock.picking'

    safra_estado_despacho = fields.Selection(
        ESTADOS_DESPACHO, string='Estado del despacho', compute='_compute_safra_estado_despacho', store=True,
        index=True)
    safra_lio_id = fields.Many2one('safra.lio', string='Lío', copy=False, index=True, readonly=True)
    safra_va_en_lio = fields.Boolean(related='carrier_id.safra_lio', string='Va en lío')
    safra_guia = fields.Selection(related='carrier_id.safra_guia', string='Tipo de guía')
    safra_entrega = fields.Selection([('entregado', 'Entregado'), ('devuelto', 'Devuelto')],
                                     string='Resultado de la entrega', copy=False, readonly=True, tracking=True)
    safra_entrega_fecha = fields.Datetime(string='Fecha de entrega', copy=False, readonly=True)
    safra_entrega_motivo = fields.Text(string='Motivo de la devolución', copy=False, readonly=True)
    safra_cajas = fields.Integer(string='Cajas', compute='_compute_safra_cajas')

    @api.depends('state', 'picking_type_code', 'move_ids.state', 'move_line_ids.result_package_id',
                 'move_line_ids.quantity', 'carrier_id.safra_lio', 'carrier_id.safra_modo', 'safra_lio_id',
                 'batch_id', 'safra_entrega')
    def _compute_safra_estado_despacho(self):
        for picking in self:
            if picking.picking_type_code != 'outgoing':
                picking.safra_estado_despacho = False
            elif picking.state == 'cancel':
                picking.safra_estado_despacho = 'cancelado'
            elif picking.safra_entrega:
                picking.safra_estado_despacho = picking.safra_entrega
            elif picking.state == 'done':
                # Recoge en fábrica: validar la entrega es entregarla.
                picking.safra_estado_despacho = ('entregado' if picking.carrier_id.safra_modo == 'recoge'
                                                 else 'despachado')
            elif picking.state != 'assigned' or any(
                    m.state not in ('assigned', 'cancel') for m in picking.move_ids):
                picking.safra_estado_despacho = 'fabricacion'
            elif not picking._safra_empacada():
                picking.safra_estado_despacho = 'empaque'
            elif picking.carrier_id.safra_lio and not picking.safra_lio_id:
                picking.safra_estado_despacho = 'lio'
            elif picking.batch_id:
                picking.safra_estado_despacho = 'rutero'
            else:
                picking.safra_estado_despacho = 'listo'

    def _safra_empacada(self):
        """Todo lo reservado de la entrega está en cajas."""
        self.ensure_one()
        lineas = self.move_line_ids.filtered(lambda ml: ml.quantity)
        return bool(lineas) and all(ml.result_package_id for ml in lineas)

    @api.depends('move_line_ids.result_package_id')
    def _compute_safra_cajas(self):
        for picking in self:
            picking.safra_cajas = len(picking.move_line_ids.result_package_id)

    # ------------------------------------------------------------ guía
    def _coordinadora_grupo(self):
        """Una guía por lío: todas sus entregas sin despachar."""
        self.ensure_one()
        if self.safra_lio_id:
            return self.safra_lio_id.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel')) | self
        return super()._coordinadora_grupo()

    def _coordinadora_registrar_evento(self, datos):
        res = super()._coordinadora_registrar_evento(datos)
        if self.coordinadora_entregada and not self.safra_entrega:
            self.sudo().write({'safra_entrega': 'entregado', 'safra_entrega_fecha': fields.Datetime.now()})
        return res

    # ------------------------------------------------------------ lío
    def _safra_clave_lio(self):
        self.ensure_one()
        destino = self.partner_id
        return (self.carrier_id.id, destino.commercial_partner_id.id,
                ' '.join(filter(None, [destino.street, destino.street2])).strip().lower(), destino.city_id.id)

    def action_safra_armar_lio(self):
        """Agrupa en un lío las cajas de las entregas pendientes del mismo
        cliente, dirección, ciudad y transportadora. Desde una sola entrega
        toma también las demás pendientes del mismo destino; si ya hay un
        lío abierto (sin guía ni salida) para ese destino, las suma a él."""
        pendientes = self.filtered(lambda p: p.safra_estado_despacho == 'lio')
        if not pendientes:
            raise UserError('Las entregas seleccionadas no están en «Pendiente armar lío»: deben estar empacadas y '
                            'su transportadora debe ir en lío.')
        claves = {p._safra_clave_lio() for p in pendientes}
        otras = self.search([('safra_estado_despacho', '=', 'lio'), ('id', 'not in', pendientes.ids),
                             ('carrier_id', 'in', [c[0] for c in claves])])
        pendientes |= otras.filtered(lambda p: p._safra_clave_lio() in claves)
        Lio = self.env['safra.lio']
        lios = Lio
        for clave in claves:
            grupo = pendientes.filtered(lambda p: p._safra_clave_lio() == clave)
            primera = grupo[:1]
            abiertos = Lio.search([('carrier_id', '=', clave[0]), ('cliente_id', '=', clave[1]),
                                   ('despachado', '=', False)])
            lio = abiertos.filtered(lambda l: l._clave() == clave and not l.guia
                                    and not l.picking_ids.batch_id.filtered('safra_salida'))[:1]
            if not lio:
                destino = primera.partner_id
                lio = Lio.create({
                    'carrier_id': clave[0], 'partner_id': destino.id, 'city_id': clave[3] or False,
                    'direccion': ' '.join(filter(None, [destino.street, destino.street2])),
                })
            grupo.write({'safra_lio_id': lio.id})
            lio.message_post(body='Entregas en el lío: %s.' % ', '.join(grupo.mapped('name')))
            lios |= lio
        if len(lios) == 1:
            return {'type': 'ir.actions.act_window', 'res_model': 'safra.lio', 'res_id': lios.id,
                    'view_mode': 'form', 'target': 'current'}
        return {'type': 'ir.actions.act_window', 'name': 'Líos', 'res_model': 'safra.lio',
                'view_mode': 'list,form', 'domain': [('id', 'in', lios.ids)]}

    def action_safra_quitar_lio(self):
        for picking in self:
            lio = picking.safra_lio_id
            if not lio:
                continue
            if picking.carrier_tracking_ref:
                raise UserError('La entrega %s ya tiene guía (%s): anúlela antes de sacarla del lío.' % (
                    picking.name, picking.carrier_tracking_ref))
            if picking.batch_id.safra_salida:
                raise UserError('El rutero de %s ya salió.' % picking.name)
            picking.safra_lio_id = False
            lio.message_post(body='%s salió del lío.' % picking.name)
        return True

    # ------------------------------------------------------------ empaque
    def action_safra_etiquetas(self):
        cajas = self.move_line_ids.result_package_id
        if not cajas:
            raise UserError('La entrega no tiene cajas: use «Poner en paquete» con las persianas.')
        return self.env.ref('website_quotes_safra.action_report_safra_etiqueta_caja').report_action(cajas)

    # ------------------------------------------------------------ entrega
    def action_safra_entregado(self):
        for picking in self:
            if picking.state != 'done':
                raise UserError('La entrega %s aún no ha salido.' % picking.name)
        self.write({'safra_entrega': 'entregado', 'safra_entrega_fecha': fields.Datetime.now(),
                    'safra_entrega_motivo': False})
        return True

    def action_safra_devuelto(self):
        if any(p.state != 'done' for p in self):
            raise UserError('Solo se marca devuelta una entrega que ya salió.')
        return {
            'type': 'ir.actions.act_window', 'name': 'Entrega devuelta', 'res_model': 'safra.entrega.devuelta',
            'view_mode': 'form', 'target': 'new', 'context': {'default_picking_ids': self.ids},
        }


class SafraEntregaDevuelta(models.TransientModel):
    _name = 'safra.entrega.devuelta'
    _description = 'Entrega devuelta'

    picking_ids = fields.Many2many('stock.picking', string='Entregas', readonly=True)
    motivo = fields.Text(string='Motivo', required=True)

    def action_confirmar(self):
        self.ensure_one()
        self.picking_ids.write({'safra_entrega': 'devuelto', 'safra_entrega_fecha': fields.Datetime.now(),
                                'safra_entrega_motivo': self.motivo})
        for picking in self.picking_ids:
            picking.message_post(body='Entrega devuelta: %s. Para reingresar la mercancía use «Devolver».'
                                      % self.motivo)
        return {'type': 'ir.actions.act_window_close'}


class StockPickingBatchSafra(models.Model):
    """Rutero: lote de entregas listas de una misma transportadora."""
    _inherit = 'stock.picking.batch'

    safra_carrier_id = fields.Many2one('delivery.carrier', string='Transportadora',
                                       compute='_compute_safra_carrier', store=True)
    safra_cajas = fields.Integer(string='Cajas', compute='_compute_safra_rutero')
    safra_salida = fields.Datetime(string='Salida confirmada', copy=False, readonly=True, tracking=True)
    safra_cerrado = fields.Boolean(string='Rutero cerrado', copy=False, readonly=True, tracking=True)
    safra_es_rutero = fields.Boolean(compute='_compute_safra_rutero')

    @api.depends('picking_ids.carrier_id', 'picking_ids.picking_type_code')
    def _compute_safra_carrier(self):
        for batch in self:
            salidas = batch.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')
            batch.safra_carrier_id = salidas.carrier_id[:1] if len(salidas.carrier_id) == 1 else False

    @api.depends('picking_ids.move_line_ids.result_package_id', 'picking_ids.picking_type_code',
                 'picking_type_id.code')
    def _compute_safra_rutero(self):
        for batch in self:
            salidas = batch.picking_ids.filtered(lambda p: p.picking_type_code == 'outgoing')
            batch.safra_es_rutero = bool(salidas) or batch.picking_type_id.code == 'outgoing'
            batch.safra_cajas = len(salidas.move_line_ids.result_package_id)

    def _safra_revisar_rutero(self, salida=False):
        """Rutero: una sola transportadora y solo entregas listas; para la
        salida, cada entrega con guía si la transportadora la exige."""
        for batch in self.filtered('safra_es_rutero'):
            pickings = batch.picking_ids.filtered(lambda p: p.state not in ('done', 'cancel'))
            if len(pickings.carrier_id) > 1 or any(not p.carrier_id for p in pickings):
                raise UserError('El rutero %s debe ser de una sola transportadora. Entregas: %s.' % (
                    batch.name, ', '.join('%s (%s)' % (p.name, p.carrier_id.name or 'sin transportadora')
                                          for p in pickings)))
            no_listas = pickings.filtered(lambda p: p.safra_estado_despacho not in ('listo', 'rutero'))
            if no_listas:
                raise UserError('Al rutero solo entran entregas listas para despachar. Revise: %s.' % ', '.join(
                    '%s (%s)' % (p.name, dict(ESTADOS_DESPACHO).get(p.safra_estado_despacho, ''))
                    for p in no_listas))
            if salida and pickings.carrier_id.safra_guia in ('api', 'manual'):
                sin_guia = pickings.filtered(lambda p: not p.carrier_tracking_ref)
                if sin_guia:
                    raise UserError('%s exige guía. Falta en: %s. %s' % (
                        pickings.carrier_id.name, ', '.join(sin_guia.mapped('name')),
                        'Use «Generar guías Coordinadora».' if pickings.carrier_id.safra_guia == 'api'
                        else 'Regístrela en el lío o en la entrega.'))

    def action_confirm(self):
        self._safra_revisar_rutero()
        return super().action_confirm()

    def action_safra_confirmar_salida(self):
        """Confirma la salida: valida las entregas del rutero e imprime el
        rutero."""
        self.ensure_one()
        if self.state == 'draft':
            self.action_confirm()
        self._safra_revisar_rutero(salida=True)
        res = self.action_done()
        if isinstance(res, dict):
            # Asistente nativo (p. ej. entregas parciales): la salida se
            # confirma cuando las entregas queden validadas.
            return res
        self._safra_marcar_salida()
        return self.action_safra_imprimir_rutero()

    def _safra_marcar_salida(self):
        for batch in self.filtered(lambda b: b.safra_es_rutero and not b.safra_salida):
            if batch.picking_ids and all(p.state in ('done', 'cancel') for p in batch.picking_ids):
                batch.safra_salida = fields.Datetime.now()

    def write(self, vals):
        res = super().write(vals)
        if vals.get('state') == 'done':
            self._safra_marcar_salida()
        return res

    def action_safra_imprimir_rutero(self):
        return self.env.ref('website_quotes_safra.action_report_safra_rutero').report_action(self)

    def action_safra_cerrar_rutero(self):
        """Las entregas que no se marcaron se dan por entregadas."""
        for batch in self:
            if not batch.safra_salida:
                raise UserError('Primero confirme la salida del rutero %s.' % batch.name)
            sin_marcar = batch.picking_ids.filtered(lambda p: p.state == 'done' and not p.safra_entrega)
            sin_marcar.write({'safra_entrega': 'entregado', 'safra_entrega_fecha': fields.Datetime.now()})
            batch.safra_cerrado = True
            batch.message_post(body='Rutero cerrado. Quedaron entregadas: %s.' % (
                ', '.join(sin_marcar.mapped('name')) or 'ninguna adicional'))
        return True


class SafraQuoteLogistica(models.Model):
    _inherit = 'safra.quote'

    picking_salida_ids = fields.One2many('stock.picking', compute='_compute_picking_salida',
                                         string='Entregas')

    def _compute_picking_salida(self):
        for quote in self:
            quote.picking_salida_ids = quote.sale_order_id.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state != 'cancel').sorted('id')

    def _entregas_portal(self):
        """Estado, transportadora y guía de cada entrega, para el portal."""
        self.ensure_one()
        estados = dict(ESTADOS_DESPACHO)
        res = []
        for picking in self.sudo().picking_salida_ids:
            enlace = False
            if picking.carrier_tracking_ref and picking.carrier_id.delivery_type not in ('fixed', 'base_on_rule'):
                try:
                    enlace = picking.carrier_id.get_tracking_link(picking)
                except Exception:  # noqa: BLE001 - el enlace es opcional
                    enlace = False
            fecha = picking.safra_entrega_fecha if picking.safra_entrega else picking.date_done
            res.append({
                'estado': estados.get(picking.safra_estado_despacho, ''),
                'transportadora': picking.carrier_id.name or '',
                'guia': picking.carrier_tracking_ref or '',
                'enlace': enlace,
                'fecha': fields.Datetime.context_timestamp(picking, fecha).strftime('%d-%m-%Y') if fecha else '',
            })
        return res

    def _transportadora_despacho(self):
        """Transportadora del pedido: la escogida (o la de la ciudad); en
        Ruta, la de la zona; Recoge en fábrica y Exportación, la de su tipo."""
        self.ensure_one()
        Carrier = self.env['delivery.carrier'].sudo()
        modo = self.despacho_modo
        if modo == 'recoge' or self.recoge_fabrica:
            return Carrier.search([('safra_modo', '=', 'recoge')], limit=1)
        if modo == 'exportacion':
            return self.carrier_id or Carrier.search([('safra_modo', '=', 'exportacion')], limit=1)
        if self.carrier_id:
            return self.carrier_id
        if modo == 'ruta' and self.despacho_zona:
            return Carrier.search([('safra_modo', '=', 'ruta'), ('safra_zona', '=', self.despacho_zona)], limit=1)
        return Carrier

    def _partner_despacho(self):
        """Contacto de entrega con los datos de despacho del pedido (hijo del
        cliente). Se reutiliza si ya existe uno igual."""
        self.ensure_one()
        cliente = self.partner_id.commercial_partner_id
        if self.recoge_fabrica or not self.despacho_direccion:
            return self.env['res.partner']
        nombre = (self.despacho_destinatario or cliente.name or '').strip()
        city = self.despacho_city_id
        Partner = self.env['res.partner'].sudo()
        existente = Partner.search([
            ('parent_id', '=', cliente.id), ('type', '=', 'delivery'), ('name', '=', nombre),
            ('street', '=', self.despacho_direccion.strip()), ('city_id', '=', city.id or False),
            ('country_id', '=', (self.despacho_country_id or city.country_id).id or False)], limit=1)
        if existente:
            return existente
        return Partner.create({
            'parent_id': cliente.id, 'type': 'delivery', 'name': nombre,
            'street': self.despacho_direccion.strip(),
            'city_id': city.id or False, 'city': city.name or False,
            'state_id': city.state_id.id or False, 'zip': city.zipcode or False,
            'country_id': (self.despacho_country_id or city.country_id).id or False,
            'phone': self.partner_id.phone or cliente.phone or False,
        })

    def _vals_despacho_venta(self):
        vals = super()._vals_despacho_venta()
        carrier = self._transportadora_despacho()
        if carrier:
            vals['carrier_id'] = carrier.id
        destino = self._partner_despacho()
        if destino:
            vals['partner_shipping_id'] = destino.id
        return vals

    def write(self, vals):
        res = super().write(vals)
        if {'despacho_zona', 'carrier_id'} & set(vals):
            self._propagar_transportadora()
        return res

    def _propagar_transportadora(self):
        """Si despachos cambia la zona o la transportadora después de
        confirmar, pasa al pedido de venta y a las entregas sin salir."""
        for quote in self.sudo().filtered('sale_order_id'):
            carrier = quote._transportadora_despacho()
            if not carrier or quote.sale_order_id.carrier_id == carrier:
                continue
            quote.sale_order_id.carrier_id = carrier
            quote.sale_order_id.picking_ids.filtered(
                lambda p: p.picking_type_code == 'outgoing' and p.state not in ('done', 'cancel')
                and not p.carrier_tracking_ref and not p.batch_id).write({'carrier_id': carrier.id})


class SaleOrderLogistica(models.Model):
    _inherit = 'sale.order'

    safra_estado_despacho = fields.Selection(ESTADOS_DESPACHO, string='Estado del despacho',
                                             compute='_compute_safra_estado_despacho')

    @api.depends('picking_ids.safra_estado_despacho')
    def _compute_safra_estado_despacho(self):
        orden = [e[0] for e in ESTADOS_DESPACHO]
        for order in self:
            estados = [p.safra_estado_despacho for p in order.picking_ids
                       if p.safra_estado_despacho and p.safra_estado_despacho != 'cancelado']
            # El estado más atrasado de sus entregas.
            order.safra_estado_despacho = min(estados, key=orden.index) if estados else False


class SafraSystemLogistica(models.Model):
    _inherit = 'safra.system'

    @api.model
    def _sembrar_transportadoras(self):
        """Transportadoras de referencia (sección 4.1). Se crean una vez;
        Safra las edita en Inventario › Configuración › Métodos de envío."""
        Carrier = self.env['delivery.carrier'].sudo()
        producto = self.env['product.product'].sudo().search([('default_code', '=', 'SAFRA-DESPACHO')], limit=1)
        if not producto:
            producto = self.env['product.product'].sudo().create({
                'name': 'Despacho', 'default_code': 'SAFRA-DESPACHO', 'type': 'service',
                'sale_ok': False, 'purchase_ok': False, 'list_price': 0.0,
            })
        coordinadora = 'coordinadora' in dict(Carrier._fields['delivery_type'].selection)
        filas = [
            ('Coordinadora', 'nacional', False, True, 'api' if coordinadora else 'manual',
             'coordinadora' if coordinadora else 'fixed'),
            ('Envía', 'nacional', False, True, 'manual', 'fixed'),
            ('TCC', 'nacional', False, True, 'manual', 'fixed'),
            ('Servientrega', 'nacional', False, True, 'manual', 'fixed'),
            ('Ruta Sur', 'ruta', 'sur', False, 'no', 'fixed'),
            ('Ruta Norte', 'ruta', 'norte', False, 'no', 'fixed'),
            ('Recoge en fábrica', 'recoge', False, False, 'no', 'fixed'),
            ('Exportación', 'exportacion', False, False, 'no', 'fixed'),
        ]
        for nombre, modo, zona, lio, guia, tipo in filas:
            vals = {'safra_modo': modo, 'safra_zona': zona, 'safra_lio': lio, 'safra_guia': guia}
            carrier = Carrier.with_context(active_test=False).search([('name', '=ilike', nombre)], limit=1)
            if carrier:
                carrier.write(vals)
                continue
            vals.update({'name': nombre, 'delivery_type': tipo, 'product_id': producto.id, 'fixed_price': 0.0,
                         'integration_level': 'rate_and_ship' if tipo == 'coordinadora' else 'rate'})
            if tipo == 'coordinadora':
                vals['prod_environment'] = False
            Carrier.create(vals)
