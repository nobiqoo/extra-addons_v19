# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestReservationReminder(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env['ir.config_parameter'].sudo().set_param('stock_report.reservation_reminder_enabled', 'True')
        cls.env['ir.config_parameter'].sudo().set_param('stock_report.reservation_reminder_days', '0')
        cls.env['ir.config_parameter'].sudo().set_param('stock_report.reservation_reminder_interval', '7')
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.env.company.id)], limit=1)
        cls.warehouse.reservation_responsible_id = False
        cls.salesman = cls.env['res.users'].create({
            'name': "Asesor Reserva", 'login': 'rr_salesman', 'email': 'asesor@example.com',
            'group_ids': [Command.set([cls.env.ref('sales_team.group_sale_salesman').id])]})
        cls.dispatcher = cls.env['res.users'].create({
            'name': "Almacenista", 'login': 'rr_dispatcher', 'email': 'almacen@example.com',
            'group_ids': [Command.set([cls.env.ref('stock.group_stock_user').id])]})
        cls.customer = cls.env['res.partner'].create({'name': "Cliente Reserva", 'email': 'cliente@example.com'})
        cls.product = cls.env['product.product'].create({
            'name': "Sábana", 'default_code': 'SAB-01', 'is_storable': True, 'list_price': 50.0})
        cls.product_no_stock = cls.env['product.product'].create({
            'name': "Cobija", 'default_code': 'COB-01', 'is_storable': True})
        cls.env['stock.quant']._update_available_quantity(cls.product, cls.warehouse.lot_stock_id, 10)

    def _order(self, qty=4, product=None):
        order = self.env['sale.order'].create({
            'partner_id': self.customer.id,
            'user_id': self.salesman.id,
            'warehouse_id': self.warehouse.id,
            'order_line': [Command.create({'product_id': (product or self.product).id, 'product_uom_qty': qty})],
        })
        order.action_confirm()
        return order

    def test_reminder_flow(self):
        order = self._order()
        no_stock = self._order(product=self.product_no_stock)
        self.assertEqual(order.order_line.qty_reserved, 4)
        self.assertFalse(no_stock.reserved_line_ids)

        orders = self.env['sale.order']._get_reservation_reminder_orders()
        self.assertIn(order, orders)
        self.assertNotIn(no_stock, orders)

        orders.filtered(lambda o: o == order)._send_reservation_reminder()
        message = order.message_ids.filtered(lambda m: m.message_type == 'comment')[:1]
        self.assertIn('SAB-01', message.body)
        self.assertEqual(message.partner_ids, self.customer | self.salesman.partner_id)
        self.assertEqual(message.author_id, self.salesman.partner_id)
        self.assertTrue(order.reservation_reminder_date)
        activity = order.activity_ids
        self.assertEqual(activity.activity_type_id,
                         self.env.ref('stock_report.mail_activity_type_dispatch'))
        self.assertEqual(activity.user_id, self.salesman, "Sin responsable de almacén va al asesor")

        # No se repite antes del intervalo; después sí, sin duplicar la actividad
        self.assertNotIn(order, self.env['sale.order']._get_reservation_reminder_orders())
        order.reservation_reminder_date = fields.Datetime.now() - timedelta(days=8)
        self.assertIn(order, self.env['sale.order']._get_reservation_reminder_orders())
        order._send_reservation_reminder()
        self.assertEqual(len(order.activity_ids), 1)

    def test_responsible(self):
        self.warehouse.reservation_responsible_id = self.dispatcher
        order = self._order()
        self.assertEqual(order._get_reservation_responsible(), self.dispatcher)
        order.picking_ids.user_id = self.salesman
        self.assertEqual(order._get_reservation_responsible(), self.salesman, "Prima el responsable de la transferencia")

    def test_customer_reply_reaches_order(self):
        order = self._order()
        order._send_reservation_reminder()
        message = order.message_ids.filtered(lambda m: m.message_type == 'comment')[:1]
        reply = (
            "From: Cliente Reserva <cliente@example.com>\r\n"
            "To: catchall@example.com\r\n"
            f"Subject: Re: {message.subject}\r\n"
            "Message-ID: <reply-reserva-1@example.com>\r\n"
            f"In-Reply-To: {message.message_id}\r\n"
            f"References: {message.message_id}\r\n"
            "Content-Type: text/plain; charset=utf-8\r\n\r\n"
            "Pueden despachar el lunes.\r\n"
        )
        thread_id = self.env['mail.thread'].message_process(False, reply)
        self.assertEqual(thread_id, order.id)
        self.assertIn('despachar el lunes', order.message_ids[0].body)

    def test_cron_disabled(self):
        order = self._order()
        self.env['ir.config_parameter'].sudo().set_param('stock_report.reservation_reminder_enabled', 'False')
        self.env['sale.order']._cron_reservation_reminder()
        self.assertFalse(order.reservation_reminder_date)

    def test_reservation_report(self):
        order = self._order(qty=4)
        no_stock = self._order(product=self.product_no_stock, qty=3)
        self.env.flush_all()
        Report = self.env['sale.reservation.report']
        line = Report.search([('order_id', '=', order.id)])
        self.assertRecordValues(line, [{
            'partner_id': self.customer.id,
            'product_id': self.product.id,
            'default_code': 'SAB-01',
            'product_uom_qty': 4.0,
            'qty_delivered': 0.0,
            'qty_reserved': 4.0,
            'qty_not_reserved': 0.0,
            'user_id': self.salesman.id,
        }])
        self.assertEqual(line.qty_reserved, order.order_line.qty_reserved, "Mismo criterio que el aviso")
        pending = Report.search([('order_id', '=', no_stock.id)])
        self.assertRecordValues(pending, [{'qty_reserved': 0.0, 'qty_not_reserved': 3.0}])
        self.assertNotIn(pending, Report.search([('qty_reserved', '>', 0)]))
        # Sin "Ver todas las reservas": clientes propios y pedidos propios, aunque sea administrador de Ventas
        group_all = self.env.ref('stock_report.group_reservation_report_all')
        other = self.env['res.users'].create({
            'name': "Otro asesor", 'login': 'rr_other',
            'group_ids': [Command.set([self.env.ref('sales_team.group_sale_manager').id,
                                       self.env.ref('stock.group_stock_manager').id])]})
        self.assertIn(line, Report.with_user(self.salesman).search([]), "Asesor del pedido")
        self.assertNotIn(line, Report.with_user(other).search([]), "Administrador de Ventas sin el permiso")
        self.assertNotIn(line, Report.with_user(self.dispatcher).search([]), "Bodega sin el permiso")
        # Cliente asignado al otro asesor: lo ve aunque el pedido sea de otro
        self.customer.user_id = other
        self.assertIn(line, Report.with_user(other).search([]), "Comercial del cliente")
        # Con el permiso ve todo
        self.dispatcher.group_ids |= group_all
        self.assertIn(pending, Report.with_user(self.dispatcher).search([]), "Ver todas las reservas")
        pdf, _ = self.env['ir.actions.report']._render_qweb_pdf(
            'stock_report.action_report_sale_reservation', (line | pending).ids)
        self.assertTrue(pdf)

    def test_manual_button(self):
        order = self._order()
        action = order.action_reservation_reminder_send()
        self.assertEqual(action['res_model'], 'mail.compose.message')
        no_stock = self._order(product=self.product_no_stock)
        with self.assertRaises(UserError):
            no_stock.action_reservation_reminder_send()

    def test_reminder_by_customer(self):
        order_a = self._order(qty=2)
        order_b = self._order(qty=3)
        other_customer = self.env['res.partner'].create({'name': "Otro cliente", 'email': 'otro@example.com'})
        order_c = self.env['sale.order'].create({
            'partner_id': other_customer.id, 'user_id': self.salesman.id, 'warehouse_id': self.warehouse.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 1})]})
        order_c.action_confirm()
        no_stock = self._order(product=self.product_no_stock)
        orders = order_a | order_b | order_c | no_stock
        wizard = self.env['sale.reservation.reminder.wizard'].with_context(
            active_model='sale.order', active_ids=orders.ids).create({})
        self.assertEqual(len(wizard.line_ids), 2, "Un correo por cliente; el pedido sin reserva no cuenta")
        line = wizard.line_ids.filtered(lambda l: l.partner_id == self.customer)
        self.assertEqual(line.order_ids, order_a | order_b)
        wizard.action_send()
        main = (order_a | order_b).sorted(lambda o: (o.date_order, o.id))[0]
        message = main.message_ids.filtered(lambda m: m.message_type == 'comment')[:1]
        self.assertIn(order_a.name, message.body)
        self.assertIn(order_b.name, message.body)
        self.assertEqual(message.partner_ids, self.customer | self.salesman.partner_id)
        self.assertTrue(all(orders[:3].mapped('reservation_reminder_date')))
        self.assertFalse(no_stock.reservation_reminder_date)
        self.assertTrue((order_a | order_b | order_c).activity_ids)
        # Sin reservas: mensaje claro
        empty = self.env['sale.reservation.reminder.wizard'].with_context(
            active_model='sale.order', active_ids=no_stock.ids).create({})
        with self.assertRaises(UserError):
            empty.action_send()
