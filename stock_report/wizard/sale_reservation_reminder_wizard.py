# -*- coding: utf-8 -*-
from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError


class SaleReservationReminderWizard(models.TransientModel):
    _name = 'sale.reservation.reminder.wizard'
    _description = 'Enviar recordatorio de reservas por cliente'

    source_line_ids = fields.Many2many(
        'sale.order.line', 'sale_reservation_reminder_wizard_source_rel', string="Líneas seleccionadas")
    include_all = fields.Boolean(
        string="Incluir todas las reservas del cliente",
        help="Agrega al correo las reservas de los demás pedidos confirmados del cliente, no solo las seleccionadas.")
    create_activity = fields.Boolean(
        string="Crear actividad de despacho", default=True,
        help="Crea la actividad Gestionar despacho en cada pedido incluido, si no tiene una abierta.")
    note = fields.Html(string="Mensaje adicional", help="Texto que se agrega al correo de todos los clientes.")
    line_ids = fields.One2many(
        'sale.reservation.reminder.wizard.line', 'wizard_id', string="Clientes",
        compute='_compute_line_ids', store=True, readonly=False)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        model = self.env.context.get('active_model')
        ids = self.env.context.get('active_ids') or []
        if model == 'sale.reservation.report':
            # Las filas del informe son las líneas de pedido (mismo id) que el usuario puede ver
            lines = self.env['sale.order.line'].browse(self.env[model].browse(ids).exists().ids)
        elif model == 'sale.order':
            lines = self.env[model].browse(ids).order_line
        else:
            lines = self.env['sale.order.line']
        res['source_line_ids'] = [Command.set(lines.ids)]
        return res

    @api.depends('source_line_ids', 'include_all')
    def _compute_line_ids(self):
        for wizard in self:
            lines = wizard.source_line_ids.filtered(lambda l: l.order_id.state == 'sale' and l.qty_reserved)
            if wizard.include_all and lines:
                partners = lines.order_id.partner_id.commercial_partner_id
                # Mismas reglas del informe: el asesor solo agrega reservas que puede ver
                report = self.env['sale.reservation.report'].search([
                    ('commercial_partner_id', 'in', partners.ids), ('qty_reserved', '>', 0)])
                lines |= self.env['sale.order.line'].browse(report.ids)
            commands = [Command.clear()]
            for partner, partner_lines in lines.grouped(lambda l: l.order_id.partner_id.commercial_partner_id).items():
                orders = partner_lines.order_id
                recipients = orders.partner_id.filtered('email') or partner.filtered('email')
                commands.append(Command.create({
                    'partner_id': partner.id,
                    'recipient_ids': [Command.set(recipients.ids)],
                    'order_ids': [Command.set(orders.ids)],
                    'sale_line_ids': [Command.set(partner_lines.ids)],
                    'user_ids': [Command.set(orders.user_id.ids)],
                }))
            wizard.line_ids = commands

    def action_send(self):
        self.ensure_one()
        to_send = self.line_ids.filtered('send')
        if not to_send:
            raise UserError(_("Ninguno de los pedidos seleccionados tiene productos reservados para avisar."))
        without_email = to_send.filtered(lambda l: not l.recipient_ids)
        if without_email:
            raise UserError(_(
                "Estos clientes no tienen correo electrónico: %s. Agrégueles un correo o desmárquelos.",
                ", ".join(without_email.partner_id.mapped('display_name'))))
        for line in to_send:
            line._send()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': _("Se envió el recordatorio de reservas a %s cliente(s).", len(to_send)),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }


class SaleReservationReminderWizardLine(models.TransientModel):
    _name = 'sale.reservation.reminder.wizard.line'
    _description = 'Cliente del recordatorio de reservas'

    wizard_id = fields.Many2one('sale.reservation.reminder.wizard', required=True, ondelete='cascade')
    send = fields.Boolean(string="Enviar", default=True)
    partner_id = fields.Many2one('res.partner', string="Cliente", required=True)
    recipient_ids = fields.Many2many(
        'res.partner', 'sale_reservation_reminder_wizard_line_recipient_rel', string="Enviar a",
        help="Contactos del cliente que reciben el correo. Los asesores de los pedidos reciben copia.")
    order_ids = fields.Many2many('sale.order', string="Pedidos")
    sale_line_ids = fields.Many2many('sale.order.line', string="Líneas reservadas")
    user_ids = fields.Many2many('res.users', string="Asesores")
    product_count = fields.Integer(string="Productos", compute='_compute_product_count')

    @api.depends('sale_line_ids')
    def _compute_product_count(self):
        for line in self:
            line.product_count = len(line.sale_line_ids)

    def _send(self):
        """ Un correo por cliente, publicado en su pedido más antiguo para que la respuesta llegue ahí;
        los demás pedidos incluidos quedan con una nota que remite a ese pedido. """
        self.ensure_one()
        orders = self.order_ids.sorted(lambda o: (o.date_order, o.id))
        main = orders[0]
        lang = self.partner_id.lang or self.env.lang
        body = self.env['ir.qweb'].with_context(lang=lang)._render(
            'stock_report.reservation_reminder_customer', {
                'partner': self.partner_id.with_context(lang=lang),
                'groups': [(order, self.sale_line_ids.filtered(lambda l: l.order_id == order).with_context(lang=lang))
                           for order in orders],
                'note': self.wizard_id.note,
                'users': self.user_ids,
                'company': main.company_id,
            })
        subject = _("%(company)s: productos reservados de %(partner)s",
                    company=main.company_id.name, partner=self.partner_id.name)
        main.message_post(
            body=body,
            subject=subject,
            partner_ids=(self.recipient_ids | self.user_ids.partner_id).ids,
            message_type='comment',
            subtype_xmlid='mail.mt_comment',
            email_layout_xmlid='mail.mail_notification_layout_with_responsible_signature',
            notify_author_mention=True,
        )
        for order in orders - main:
            order.message_post(
                body=Markup(_("Las reservas de este pedido se incluyeron en el recordatorio enviado al cliente desde el pedido %s.")) % main._get_html_link(),
                subtype_xmlid='mail.mt_note',
            )
        orders.reservation_reminder_date = fields.Datetime.now()
        if self.wizard_id.create_activity:
            orders._schedule_dispatch_activity()
