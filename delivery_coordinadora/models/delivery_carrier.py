# -*- coding: utf-8 -*-
import base64
import secrets

from odoo import fields, models
from odoo.exceptions import UserError

from .coordinadora_request import CoordinadoraRequest


class DeliveryCarrier(models.Model):
    _inherit = 'delivery.carrier'

    delivery_type = fields.Selection(
        selection_add=[('coordinadora', 'Coordinadora')],
        ondelete={'coordinadora': lambda recs: recs.write({'delivery_type': 'fixed', 'fixed_price': 0})})

    coordinadora_modo = fields.Selection([('soap', 'SOAP (servicio actual)'), ('suite', 'Suite REST (API nueva)')],
                                         string='Servicio', default='soap',
                                         help='SOAP es el servicio que hoy usa Safra en producción. La Suite REST tiene '
                                              'pendientes de validación con Coordinadora (forma de la respuesta de guías y etiquetas).')
    coordinadora_nit = fields.Char(string='NIT del cliente', groups='base.group_system')
    coordinadora_division = fields.Char(string='División', default='00', groups='base.group_system')
    coordinadora_codigo_cuenta = fields.Integer(string='Código de cuenta', default=1, groups='base.group_system')
    coordinadora_nivel_servicio = fields.Integer(string='Nivel de servicio', default=1,
                                                 help='1 Estándar · 22 Recaudo contra entrega · 10 con datos de quien recibe.',
                                                 groups='base.group_system')
    coordinadora_tipo_etiqueta = fields.Char(string='Tipo de rótulo', default='55',
                                             help='55 = Genérico 10x10 adhesivo (el que usa Safra hoy).', groups='base.group_system')
    # SOAP
    coordinadora_soap_url = fields.Char(string='URL SOAP', help='Vacío: sandbox en pruebas; en producción, la URL que entregue Coordinadora.',
                                        groups='base.group_system')
    coordinadora_id_cliente = fields.Char(string='Id cliente (SOAP)', groups='base.group_system')
    coordinadora_soap_usuario = fields.Char(string='Usuario SOAP', groups='base.group_system')
    coordinadora_soap_clave = fields.Char(string='Clave SOAP', groups='base.group_system')
    # Suite REST
    coordinadora_suite_url = fields.Char(string='URL Suite', groups='base.group_system')
    coordinadora_client_id = fields.Char(string='Client ID (Suite)', groups='base.group_system')
    coordinadora_client_secret = fields.Char(string='Client secret (Suite)', groups='base.group_system')
    coordinadora_id_proceso = fields.Char(string='Id proceso (Suite)', groups='base.group_system')
    coordinadora_usuario_suite = fields.Char(string='Usuario (correo) Suite', groups='base.group_system')
    # JSON-RPC (seguimiento y novedades)
    coordinadora_jsonrpc_url = fields.Char(string='URL JSON-RPC', groups='base.group_system')
    coordinadora_api_key = fields.Char(string='API key JSON-RPC', groups='base.group_system')
    coordinadora_api_clave = fields.Char(string='Clave JSON-RPC', groups='base.group_system')
    # Webhook
    coordinadora_push_token = fields.Char(string='Secreto del webhook', copy=False, groups='base.group_system',
                                          help='Va en la URL que se registra en Coordinadora: /coordinadora/push/tracking?token=<secreto>')
    coordinadora_peso_defecto = fields.Float(string='Peso por bulto si no hay paquete (kg)', default=5.0)
    coordinadora_dim_defecto = fields.Char(string='Dimensiones por defecto (cm, LxAxH)', default='120x20x20')

    def _coordinadora_cliente(self):
        self.ensure_one()
        return CoordinadoraRequest(self)

    def action_coordinadora_generar_token(self):
        for carrier in self:
            carrier.coordinadora_push_token = secrets.token_urlsafe(24)

    # ------------------------------------------------------------------ datos del envío
    def _coordinadora_dane(self, partner):
        """Código de ciudad de Coordinadora (DANE de 5 dígitos + '000')."""
        city = partner.city_id if 'city_id' in partner._fields else False
        codigo = (getattr(city, 'dian_code', False) or getattr(city, 'l10n_co_edi_code', False) or '') if city else ''
        codigo = (codigo or partner.zip or '').strip()
        if len(codigo) == 5 and codigo.isdigit():
            codigo += '000'
        if len(codigo) != 8:
            raise UserError('No se encontró el código DANE de la ciudad de %s (ciudad «%s»). Configure la ciudad con su código.'
                            % (partner.display_name, partner.city or ''))
        return codigo

    def _coordinadora_persona(self, partner):
        # El contacto de entrega suele ser hijo del cliente: NIT, teléfono y
        # correo salen de él o de la empresa.
        empresa = partner.commercial_partner_id
        return {'nit': (partner.vat or empresa.vat or '').replace('-', '').split(' ')[0] or '1',
                'nombre': (partner.name or empresa.name or '')[:60],
                'direccion': ' '.join(filter(None, [partner.street, partner.street2]))[:100],
                'ciudad': self._coordinadora_dane(partner),
                'telefono': partner.phone or getattr(partner, 'mobile', '') or empresa.phone or '',
                'correo': partner.email or empresa.email or ''}

    def _coordinadora_paquetes(self, pickings):
        """Un bulto por caja (paquete) de las entregas; sin cajas, un bulto
        con las unidades de las entregas."""
        try:
            largo, ancho, alto = [float(x) for x in (self.coordinadora_dim_defecto or '120x20x20').lower().split('x')]
        except ValueError:
            largo, ancho, alto = 120.0, 20.0, 20.0
        paquetes = []
        for pkg in pickings.move_line_ids.result_package_id:
            tipo = pkg.package_type_id
            paquetes.append({'ubl': 0, 'unidades': 1, 'referencia': pkg.name,
                             'largo': tipo.packaging_length or largo, 'ancho': tipo.width or ancho, 'alto': tipo.height or alto,
                             'peso': round(pkg.shipping_weight or pkg.weight or self.coordinadora_peso_defecto, 2)})
        if not paquetes:
            paquetes.append({'ubl': 0, 'unidades': max(int(sum(pickings.move_ids.mapped('product_uom_qty'))), 1),
                             'referencia': ', '.join(pickings.mapped('name')), 'largo': largo, 'ancho': ancho, 'alto': alto,
                             'peso': round(sum(p.shipping_weight or p.weight for p in pickings) or self.coordinadora_peso_defecto, 2)})
        return paquetes

    def _coordinadora_valor_declarado(self, pickings):
        """Suma del precio (antes de IVA) de lo que va en las entregas: las
        persianas de las cajas. El flete y los servicios no llevan
        movimiento de inventario, así que no cuentan."""
        valor = 0.0
        for move in pickings.move_ids.filtered(lambda m: m.state != 'cancel'):
            linea = move.sale_line_id if 'sale_line_id' in move._fields else False
            if linea and linea.product_uom_qty:
                valor += linea.price_subtotal * (move.product_uom_qty / linea.product_uom_qty)
            else:
                valor += move.product_id.list_price * move.product_uom_qty
        return valor

    def _coordinadora_envio(self, pickings):
        """Datos de una guía para un grupo de entregas del mismo destino
        (`stock.picking._coordinadora_grupo`)."""
        picking = pickings[:1]
        origen = picking.picking_type_id.warehouse_id.partner_id or picking.company_id.partner_id
        ventas = pickings.sale_id if 'sale_id' in pickings._fields else self.env['sale.order']
        notas = ' '.join(str(p.note) for p in pickings if p.note)
        return {'remitente': self._coordinadora_persona(origen), 'destinatario': self._coordinadora_persona(picking.partner_id),
                'valor_declarado': round(self._coordinadora_valor_declarado(pickings)),
                'paquetes': self._coordinadora_paquetes(pickings),
                'contenido': 'Persianas y cortinas',
                'referencia': (', '.join(ventas.mapped('name')) or picking.origin or picking.name)[:60],
                'observaciones': notas[:100]}

    # ------------------------------------------------------------------ API de delivery.carrier
    def coordinadora_rate_shipment(self, order):
        if self.coordinadora_modo != 'suite':
            return {'success': False, 'price': 0.0, 'warning_message': False,
                    'error_message': 'El cotizador de Coordinadora solo está disponible con la Suite REST.'}
        try:
            origen = self._coordinadora_dane(order.warehouse_id.partner_id or order.company_id.partner_id)
            destino = self._coordinadora_dane(order.partner_shipping_id)
            peso = sum(l.product_id.weight * l.product_uom_qty for l in order.order_line if not l.is_delivery) or self.coordinadora_peso_defecto
            largo, ancho, alto = [float(x) for x in (self.coordinadora_dim_defecto or '120x20x20').lower().split('x')]
            res = CoordinadoraRequest(self).suite_cotizar(origen, destino, order.amount_untaxed,
                                                          [{'ubl': 0, 'alto': alto, 'ancho': ancho, 'largo': largo, 'peso': peso, 'unidades': 1}])
        except UserError as e:
            return {'success': False, 'price': 0.0, 'error_message': str(e), 'warning_message': False}
        return {'success': True, 'price': res['precio'], 'error_message': False,
                'warning_message': res.get('dias') and 'Entrega estimada: %s día(s)' % res['dias'] or False}

    def coordinadora_send_shipping(self, pickings):
        """Una guía por grupo de entregas del mismo destino; la guía queda en
        todas las entregas del grupo."""
        cliente = CoordinadoraRequest(self)
        resultados = []
        for picking in pickings:
            grupo = picking._coordinadora_grupo()
            envio = self._coordinadora_envio(grupo)
            if self.coordinadora_modo == 'suite':
                guia = cliente.suite_crear_guia(envio)
                pdf = guia['pdf'] or cliente.suite_etiqueta([guia['guia']])
            else:
                guia = cliente.soap_generar_guia(envio)
                pdf = guia['pdf'] or cliente.soap_imprimir_rotulos([guia['guia']])
            adjuntos = []
            if pdf:
                adjuntos.append(('Coordinadora-%s.pdf' % guia['guia'], base64.b64decode(pdf)))
            picking.message_post(body='Guía Coordinadora %s generada (%d bulto(s), valor declarado $ %s).' % (
                guia['guia'], len(envio['paquetes']), '{:,.0f}'.format(envio['valor_declarado']).replace(',', '.')),
                attachments=adjuntos)
            vals = {'coordinadora_estado': 'Guía generada', 'coordinadora_id_remision': guia.get('id_remision') or False,
                    'coordinadora_rechazo': False}
            grupo.write(vals)
            otras = grupo - picking
            if otras:
                otras.write({'carrier_tracking_ref': guia['guia']})
                for otra in otras:
                    otra.message_post(body='Guía Coordinadora %s generada con %s.' % (guia['guia'], picking.name))
            resultados.append({'exact_price': 0.0, 'tracking_number': guia['guia']})
        return resultados

    def coordinadora_get_tracking_link(self, picking):
        return 'https://coordinadora.com/rastreo/rastreo-de-guia/detalle-de-rastreo-de-guia/?guia=%s' % (picking.carrier_tracking_ref or '')

    def coordinadora_cancel_shipment(self, pickings):
        """Anula la guía en Coordinadora. El motivo llega en el contexto
        (`coordinadora_motivo`, asistente «Anular guía»). La anulación
        aplica a todas las entregas que comparten la guía."""
        cliente = CoordinadoraRequest(self)
        motivo = self.env.context.get('coordinadora_motivo') or ''
        hechas = set()
        for picking in pickings:
            guia = picking.carrier_tracking_ref
            if not guia or guia in hechas:
                continue
            if self.coordinadora_modo == 'suite':
                cliente.reportar_novedad_cancelar(guia, self.env.user.name)
            else:
                cliente.soap_anular_guia(guia)
            hechas.add(guia)
            grupo = picking | self.env['stock.picking'].search([('carrier_tracking_ref', '=', guia)])
            for p in grupo:
                p.message_post(body='Guía Coordinadora %s anulada%s.' % (guia, ': %s' % motivo if motivo else ''))
            grupo.write({'carrier_tracking_ref': False, 'carrier_price': 0.0, 'coordinadora_estado': 'Anulada',
                         'coordinadora_id_remision': False})
