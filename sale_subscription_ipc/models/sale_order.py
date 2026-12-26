# -*- coding: utf-8 -*-
import logging

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.fields import Domain
from odoo.tools import float_round, formatLang

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    apply_ipc_increase = fields.Boolean(
        string='Aplicar aumento IPC anual',
        help='Al cumplir cada año desde la fecha de inicio, el valor de las '
             'líneas recurrentes se aumenta según el IPC anual registrado en Ajustes.')
    last_ipc_increase_date = fields.Date(
        string='Último aumento IPC', readonly=True, copy=False)
    next_ipc_increase_date = fields.Date(
        string='Próximo aumento IPC', compute='_compute_next_ipc_increase_date', store=True)

    @api.depends('apply_ipc_increase', 'start_date', 'last_ipc_increase_date')
    def _compute_next_ipc_increase_date(self):
        for order in self:
            if not order.apply_ipc_increase or not order.start_date:
                order.next_ipc_increase_date = False
            elif order.last_ipc_increase_date:
                order.next_ipc_increase_date = order.last_ipc_increase_date + relativedelta(years=1)
            else:
                order.next_ipc_increase_date = order.start_date + relativedelta(years=1)

    def _recurring_invoice_domain(self, extra_domain=None):
        """ Deja por fuera los contratos que la tarea de facturación ya revisó.

        Odoo 19 quitó esta condición, que la 17 sí tenía: con más de 30 contratos
        vencidos que no se pueden facturar (p. ej. con una factura en borrador), la
        tarea vuelve a tomar los mismos y se relanza sin parar.
        """
        domain = super()._recurring_invoice_domain(extra_domain)
        return Domain.AND([domain, [('is_invoice_cron', '=', False)]])

    @api.model
    def _cron_apply_ipc_increase(self):
        today = fields.Date.context_today(self)
        orders = self.search([
            ('is_subscription', '=', True),
            ('subscription_state', '=', '3_progress'),
            ('apply_ipc_increase', '=', True),
            ('next_ipc_increase_date', '<=', today),
        ])
        for order in orders:
            order._apply_ipc_increase(today)

    def _apply_ipc_increase(self, today):
        self.ensure_one()
        precision = self.env['decimal.precision'].precision_get('Product Price')
        while self.next_ipc_increase_date and self.next_ipc_increase_date <= today:
            increase_date = self.next_ipc_increase_date
            ipc = self.env['ipc.year'].search([('year', '=', increase_date.year)], limit=1)
            if not ipc:
                _logger.warning(
                    'Suscripción %s: no hay IPC registrado para el año %s, '
                    'aumento pendiente del %s no aplicado.',
                    self.name, increase_date.year, increase_date)
                break
            lines = self.order_line.filtered(
                lambda line: line.recurring_invoice and not line.display_type)
            details = []
            for line in lines:
                old_price = line.price_unit
                new_price = float_round(
                    old_price * (1 + ipc.percentage / 100.0), precision_digits=precision)
                line.price_unit = new_price
                details.append('%s: %s → %s' % (
                    line.product_id.display_name or line.name,
                    formatLang(self.env, old_price, currency_obj=self.currency_id),
                    formatLang(self.env, new_price, currency_obj=self.currency_id),
                ))
            self.last_ipc_increase_date = increase_date
            title = _(
                'Aumento IPC %(percentage)s%% del año %(year)s aplicado '
                '(aniversario %(date)s):',
                percentage=ipc.percentage, year=increase_date.year, date=increase_date)
            item_list = Markup('').join(Markup('<li>%s</li>') % d for d in details)
            self.message_post(body=Markup('<p>%s</p><ul>%s</ul>') % (title, item_list))
