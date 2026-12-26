# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import models, fields, _
from odoo.exceptions import ValidationError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    documentation = fields.Selection(
        related='partner_id.documentation', store=True)

    def button_confirm(self):
        for order in self:
            if order.partner_id.documentation == 'no':
                raise ValidationError(
                    _('Contact does not have updated documentation, please request it'))
        return super(PurchaseOrder, self).button_confirm()
