# -*- coding: utf-8 -*-
from odoo import models


class StockRule(models.Model):
    _inherit = 'stock.rule'

    def _make_mo_get_domain(self, procurement, bom):
        """Una OF por línea del pedido: dos persianas del mismo sistema con medidas
        distintas no se juntan en la misma orden."""
        domain = super()._make_mo_get_domain(procurement, bom)
        if procurement.values.get('sale_line_id'):
            domain += (('sale_line_id', '=', procurement.values['sale_line_id']),)
        return domain

    def _should_auto_confirm_procurement_mo(self, p):
        """La OF con fórmulas en revisión queda en borrador hasta corregir y recalcular."""
        if p.safra_formula_estado == 'revision':
            return False
        return super()._should_auto_confirm_procurement_mo(p)
