# -*- coding: utf-8 -*-
from odoo import _, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_confirm(self):
        for order in self:
            order.partner_id._check_partner_approved('sale', _('el pedido de venta %s', order.name))
        return super().action_confirm()
