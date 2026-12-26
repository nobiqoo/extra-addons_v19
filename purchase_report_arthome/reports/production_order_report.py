# -*- coding: utf-8 -*-

from odoo import api, models


class ReportPurchaseReportArthomeReportProductionOrder(models.AbstractModel):
    _name = 'report.purchase_report_arthome.report_production_order'
    _description = 'Production Order Report'

    @api.model
    def _get_report_values(self, docids, data=None):
        """Entrega a la plantilla las órdenes con su detalle de insumos ya calculado."""
        docs = self.env['purchase.order'].browse(docids)
        return {
            'doc_ids': docids,
            'doc_model': 'purchase.order',
            'docs': docs,
            'production_data': {order.id: order._get_production_order_lines() for order in docs},
            'customer_data': {order.id: order._get_production_order_customer() for order in docs},
        }
