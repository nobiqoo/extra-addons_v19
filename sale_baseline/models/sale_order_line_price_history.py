# -*- coding: utf-8 -*-
from odoo import _, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    def action_open_price_history(self):
        self.ensure_one()
        partner = self.order_id.partner_id.commercial_partner_id
        action = self.env['ir.actions.act_window']._for_xml_id(
            'sale_baseline.action_sale_price_history')
        action.update({
            'name': _("Historial de precios: %(product)s - %(partner)s",
                      product=self.product_id.display_name, partner=partner.display_name),
            'domain': [('partner_id', '=', partner.id), ('product_id', '=', self.product_id.id)],
            'context': {'search_default_filter_invoice': 1, 'price_history_dialog': True, 'dialog_size': 'extra-large'},
            'views': [(self.env.ref('sale_baseline.sale_price_history_view_list_popup').id, 'list')],
            'view_mode': 'list',
            'target': 'new',
        })
        return action
