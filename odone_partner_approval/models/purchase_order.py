# -*- coding: utf-8 -*-
from odoo import _, models


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    def button_confirm(self):
        for order in self:
            order.partner_id._check_partner_approved('purchase', _('la orden de compra %s', order.name))
        return super().button_confirm()
