# -*- coding: utf-8 -*-
from odoo import models

PRICE_EXCEPTION_BLOCKED_REPORTS = {
    'sale.report_saleorder',
    'sale.report_saleorder_raw',
    'sale.report_saleorder_pro_forma',
}


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _check_sale_price_exception(self, report_ref, res_ids):
        """Impide generar los formatos de cotización con precios bajo el mínimo sin aprobación."""
        if not res_ids:
            return
        report = self._get_report(report_ref)
        if report.model != 'sale.order' or report.report_name not in PRICE_EXCEPTION_BLOCKED_REPORTS:
            return
        if isinstance(res_ids, int):
            res_ids = [res_ids]
        self.env['sale.order'].sudo().browse(res_ids)._check_price_exception_blocking()

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        self._check_sale_price_exception(report_ref, res_ids)
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)

    def _render_qweb_html(self, report_ref, docids, data=None):
        self._check_sale_price_exception(report_ref, docids)
        return super()._render_qweb_html(report_ref, docids, data=data)
