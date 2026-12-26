# -*- coding: utf-8 -*-
import json
import logging
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from .coordinadora_request import CoordinadoraRequest

_logger = logging.getLogger(__name__)

ENTREGADA = ('6',)  # código de tracking «ENTREGADA» (catálogo completo pendiente con Coordinadora)


class CoordinadoraEvento(models.Model):
    _name = 'coordinadora.evento'
    _description = 'Evento de seguimiento Coordinadora'
    _order = 'fecha desc, id desc'

    picking_id = fields.Many2one('stock.picking', index=True, ondelete='cascade')
    guia = fields.Char(index=True, required=True)
    codigo = fields.Char()
    codigo_estado = fields.Char()
    descripcion = fields.Char()
    fecha = fields.Datetime()
    datos = fields.Text()


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    coordinadora_estado = fields.Char(string='Estado Coordinadora', copy=False, tracking=True)
    coordinadora_id_remision = fields.Char(string='Id remisión Coordinadora', copy=False)
    coordinadora_entregada = fields.Boolean(string='Entregada por Coordinadora', copy=False)
    coordinadora_evento_ids = fields.One2many('coordinadora.evento', 'picking_id', string='Seguimiento')
    coordinadora_rechazo = fields.Text(string='Rechazo de Coordinadora', copy=False, readonly=True,
                                       help='Lo que respondió Coordinadora al rechazar la guía. Corrija el dato y '
                                            'use «Reintentar guía».')
    coordinadora_revisada = fields.Datetime(string='Última revisión de anulación', copy=False, readonly=True)

    def _coordinadora_grupo(self):
        """Entregas que van en la misma guía que esta. Por defecto, solo
        ella; otros módulos agrupan (p. ej. las entregas de un lío)."""
        self.ensure_one()
        return self

    def _coordinadora_generar(self):
        """Genera la guía de cada entrega sin guía (una por grupo). Si
        Coordinadora rechaza una, deja el motivo y sigue con las demás.
        Devuelve (generadas, rechazadas)."""
        generadas = rechazadas = self.env['stock.picking']
        for picking in self:
            if picking.carrier_tracking_ref:
                continue
            try:
                with self.env.cr.savepoint():
                    picking.send_to_shipper()
                generadas |= picking._coordinadora_grupo()
            except UserError as e:
                grupo = picking._coordinadora_grupo()
                grupo.write({'coordinadora_estado': 'Rechazada', 'coordinadora_rechazo': str(e)})
                picking.message_post(body='Coordinadora rechazó la guía: %s' % e)
                rechazadas |= grupo
        return generadas, rechazadas

    @api.model
    def _coordinadora_aviso(self, generadas, rechazadas):
        """Aviso del resultado: el rechazo queda guardado en la entrega
        (un error desharía ese registro)."""
        if rechazadas:
            mensaje = 'Coordinadora rechazó la guía de %s: %s' % (
                ', '.join(rechazadas.mapped('name')), rechazadas[:1].coordinadora_rechazo)
            tipo = 'danger'
        else:
            mensaje = 'Guía generada: %s.' % ', '.join(sorted(set(generadas.mapped('carrier_tracking_ref'))))
            tipo = 'success'
        return {'type': 'ir.actions.client', 'tag': 'display_notification',
                'params': {'title': 'Coordinadora', 'message': mensaje, 'type': tipo, 'sticky': bool(rechazadas),
                           'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}}}

    def action_coordinadora_reintentar(self):
        """Vuelve a pedir la guía de una entrega que Coordinadora rechazó."""
        pickings = self.filtered(lambda p: p.carrier_id.delivery_type == 'coordinadora' and not p.carrier_tracking_ref)
        if not pickings:
            raise UserError('No hay entregas de Coordinadora sin guía para reintentar.')
        return self._coordinadora_aviso(*pickings._coordinadora_generar())

    def action_coordinadora_anular(self):
        """Asistente para anular la guía con un motivo."""
        self.ensure_one()
        if not self.carrier_tracking_ref:
            raise UserError('La entrega %s no tiene guía.' % self.name)
        return {
            'type': 'ir.actions.act_window', 'name': 'Anular guía', 'res_model': 'coordinadora.anular',
            'view_mode': 'form', 'target': 'new',
            'context': {'default_picking_id': self.id},
        }

    @api.model
    def _cron_coordinadora_revisar_anuladas(self, dias=30):
        """Todos los días (6:30 a. m.): consulta en Coordinadora las guías de
        los últimos `dias` que no se han entregado y marca las que
        Coordinadora anuló, con una actividad para el responsable.
        La forma exacta del estado «anulada» en la respuesta de
        Seguimiento.simple está pendiente de confirmar con Coordinadora:
        se busca la palabra «anul» en la respuesta."""
        desde = fields.Datetime.now() - timedelta(days=dias)
        pickings = self.search([
            ('carrier_id.delivery_type', '=', 'coordinadora'), ('carrier_tracking_ref', '!=', False),
            ('coordinadora_entregada', '=', False), ('coordinadora_estado', 'not ilike', 'anulada'),
            ('state', '!=', 'cancel'), ('create_date', '>=', desde)])
        vistas = set()
        for picking in pickings:
            guia = picking.carrier_tracking_ref
            if guia in vistas:
                continue
            vistas.add(guia)
            try:
                res = picking.carrier_id._coordinadora_cliente().seguimiento(guia)
            except UserError as e:
                _logger.warning('Coordinadora: no se pudo revisar la guía %s: %s', guia, e)
                continue
            grupo = pickings.filtered(lambda p: p.carrier_tracking_ref == guia)
            grupo.write({'coordinadora_revisada': fields.Datetime.now()})
            if 'anul' not in json.dumps(res, ensure_ascii=False, default=str).lower():
                continue
            grupo.write({'coordinadora_estado': 'Anulada por Coordinadora'})
            for p in grupo:
                p.message_post(body='Coordinadora reporta la guía %s como anulada. Genere una guía nueva.' % guia)
                p.activity_schedule('mail.mail_activity_data_warning', fields.Date.today(),
                                    summary='Guía %s anulada por Coordinadora' % guia,
                                    user_id=p.user_id.id or self.env.uid)

    def action_coordinadora_consultar(self):
        """Consulta el estado de la guía (JSON-RPC Seguimiento.simple)."""
        for picking in self.filtered(lambda p: p.carrier_id.delivery_type == 'coordinadora' and p.carrier_tracking_ref):
            res = CoordinadoraRequest(picking.carrier_id).seguimiento(picking.carrier_tracking_ref)
            picking.message_post(body='Seguimiento Coordinadora: %s' % json.dumps(res, ensure_ascii=False, default=str)[:2000])

    def _coordinadora_registrar_evento(self, datos):
        """Registra un evento del push de tracking (payload ya decodificado)."""
        self.ensure_one()
        fecha = None
        if datos.get('fecha'):
            fecha = '%s %s' % (datos['fecha'], (datos.get('hora') or '00:00:00')[:8])
        descripcion = datos.get('desc_estado') or datos.get('comment') or ''
        self.env['coordinadora.evento'].sudo().create({
            'picking_id': self.id, 'guia': datos.get('tracking_number') or self.carrier_tracking_ref,
            'codigo': datos.get('codigo'), 'codigo_estado': datos.get('codigo_estado'), 'descripcion': descripcion,
            'fecha': fecha, 'datos': json.dumps(datos, ensure_ascii=False)})
        vals = {'coordinadora_estado': descripcion or datos.get('codigo')}
        if str(datos.get('codigo')) in ENTREGADA:
            vals['coordinadora_entregada'] = True
        self.sudo().write(vals)
        self.sudo().message_post(body='Coordinadora: %s (%s %s)' % (descripcion, datos.get('fecha') or '', (datos.get('hora') or '')[:8]))


class StockPickingBatch(models.Model):
    _inherit = 'stock.picking.batch'

    def action_coordinadora_generar_guias(self):
        """Genera las guías de Coordinadora de las entregas del rutero que aún no la tienen."""
        for batch in self:
            pendientes = batch.picking_ids.filtered(
                lambda p: p.carrier_id.delivery_type == 'coordinadora' and not p.carrier_tracking_ref and p.state != 'cancel')
            if not pendientes:
                raise UserError('No hay entregas de Coordinadora sin guía en %s.' % batch.name)
            generadas, rechazadas = pendientes._coordinadora_generar()
            if rechazadas:
                batch.message_post(body='Coordinadora rechazó la guía de %s. Revise el motivo en cada entrega y '
                                        'use «Reintentar guía».' % ', '.join(rechazadas.mapped('name')))
            if len(self) == 1:
                return self.env['stock.picking']._coordinadora_aviso(generadas, rechazadas)
        return True


class CoordinadoraAnular(models.TransientModel):
    _name = 'coordinadora.anular'
    _description = 'Anular guía de Coordinadora'

    picking_id = fields.Many2one('stock.picking', required=True, readonly=True)
    guia = fields.Char(related='picking_id.carrier_tracking_ref', string='Guía')
    motivo = fields.Text(string='Motivo', required=True)

    def action_anular(self):
        self.ensure_one()
        self.picking_id.carrier_id.with_context(coordinadora_motivo=self.motivo).cancel_shipment(self.picking_id)
        return {'type': 'ir.actions.act_window_close'}
