# -*- coding: utf-8 -*-
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import formatLang, str2bool

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    reserved_line_ids = fields.Many2many(
        'sale.order.line', string="Líneas con productos reservados", compute='_compute_reserved_line_ids')
    reservation_reminder_date = fields.Datetime(
        string="Último aviso de reserva", readonly=True, copy=False,
        help="Fecha del último correo al cliente con sus productos reservados.")

    @api.depends('order_line.qty_reserved')
    def _compute_reserved_line_ids(self):
        for order in self:
            order.reserved_line_ids = order.order_line.filtered('qty_reserved')

    def _get_reservation_responsible(self):
        """ Responsable de la transferencia, responsable de despachos del almacén o asesor del pedido. """
        self.ensure_one()
        moves = self.reserved_line_ids._get_reserved_moves()
        return (
            moves.picking_id.user_id[:1]
            or moves.picking_type_id.warehouse_id.reservation_responsible_id[:1]
            or self.warehouse_id.reservation_responsible_id
            or self.user_id
        )

    def _send_reservation_reminder(self):
        template = self.env.ref('stock_report.mail_template_reservation_reminder')
        for order in self:
            order.with_context(force_send=True).message_post_with_source(
                template,
                message_type='comment',
                # El asesor es el remitente: el editor lo quita de los destinatarios si no se le pasan
                partner_ids=[Command.set((order.partner_id | order.user_id.partner_id).ids)],
                notify_author_mention=True,
                email_layout_xmlid='mail.mail_notification_layout_with_responsible_signature',
                subtype_xmlid='mail.mt_comment',
            )
            order.reservation_reminder_date = fields.Datetime.now()
            order._schedule_dispatch_activity()

    def _schedule_dispatch_activity(self):
        """ Actividad "Gestionar despacho" para el responsable, si el pedido no tiene una abierta. """
        activity_type = self.env.ref('stock_report.mail_activity_type_dispatch')
        for order in self:
            if order.activity_ids.filtered(lambda a: a.activity_type_id == activity_type):
                continue
            responsible = order._get_reservation_responsible()
            lang_env = order.with_context(lang=responsible.lang or order.env.lang).env
            products = Markup('').join(
                Markup('<li>%s: %s %s</li>') % (
                    line.product_id.display_name, formatLang(lang_env, line.qty_reserved, dp='Product Unit'),
                    line.product_uom_id.name)
                for line in order.reserved_line_ids.with_env(lang_env)
            )
            order.activity_schedule(
                'stock_report.mail_activity_type_dispatch',
                user_id=responsible.id,
                note=Markup('<p>%s</p><ul>%s</ul>') % (
                    _("Coordinar con el cliente el despacho de los productos reservados:"), products),
            )

    @api.model
    def _get_reservation_reminder_orders(self):
        ICP = self.env['ir.config_parameter'].sudo()
        days = int(ICP.get_param('stock_report.reservation_reminder_days', 1) or 0)
        interval = int(ICP.get_param('stock_report.reservation_reminder_interval', 7) or 0)
        now = fields.Datetime.now()
        move_lines = self.env['stock.move.line'].search([
            ('move_id.sale_line_id.order_id.state', '=', 'sale'),
            ('move_id.state', 'in', ('assigned', 'partially_available')),
            ('move_id.picking_code', 'in', ('outgoing', 'internal')),
            ('move_id.origin_returned_move_id', '=', False),
        ])
        # Días reservado: desde la primera reserva (creación de la línea de operación) aún pendiente
        reserved_since = {}
        for move_line in move_lines:
            order = move_line.move_id.sale_line_id.order_id
            reserved_since[order] = min(reserved_since.get(order, move_line.create_date), move_line.create_date)
        orders = self.browse()
        for order, since in reserved_since.items():
            if since > now - timedelta(days=days):
                continue
            last = order.reservation_reminder_date
            if last and (not interval or last > now - timedelta(days=interval)):
                continue
            orders |= order
        return orders.filtered('reserved_line_ids')

    @api.model
    def _cron_reservation_reminder(self):
        if not str2bool(self.env['ir.config_parameter'].sudo().get_param('stock_report.reservation_reminder_enabled')):
            return
        orders = self._get_reservation_reminder_orders()
        self.env['ir.cron']._commit_progress(remaining=len(orders))
        for order in orders:
            order = order[0]  # Evita precargar tras cada commit
            try:
                order._send_reservation_reminder()
            except Exception:
                self.env.cr.rollback()
                _logger.exception("No se pudo enviar el aviso de reserva del pedido %s", order.name)
            if not self.env['ir.cron']._commit_progress(processed=1):
                break

    def action_reservation_reminder_send(self):
        """ Abre el editor de correo con la plantilla del aviso de reserva. """
        self.ensure_one()
        if not self.reserved_line_ids:
            raise UserError(_(
                "El pedido %s no tiene productos reservados en este momento: no hay inventario separado en el "
                "alistamiento ni en la entrega. Cuando bodega reserve los productos podrá enviar el aviso.", self.name))
        template = self.env.ref('stock_report.mail_template_reservation_reminder')
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'mail.compose.message',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'new',
            'context': {
                'default_model': 'sale.order',
                'default_res_ids': self.ids,
                'default_template_id': template.id,
                'default_composition_mode': 'comment',
                'default_partner_ids': (self.partner_id | self.user_id.partner_id).ids,
                'default_notify_author_mention': True,
                'default_email_layout_xmlid': 'mail.mail_notification_layout_with_responsible_signature',
                'mark_reservation_reminder': True,
            },
        }

    def message_post(self, **kwargs):
        if self.env.context.get('mark_reservation_reminder'):
            self.reservation_reminder_date = fields.Datetime.now()
        return super().message_post(**kwargs)
