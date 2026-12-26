# -*- coding: utf-8 -*-

from odoo import _, api, models
from odoo.exceptions import ValidationError


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    @api.constrains('location_id', 'quantity')
    def _check_negative_inventory(self):
        for record in self:
            location = record.location_id
            quantity = record.quantity
            product = record.product_id
            if location and location.usage == 'internal' and quantity < 0:
                if not self.env.company.negative_inventory and not record._is_subcontract_negative_allowed():
                    raise ValidationError(
                        _('No negative moves allowed. Location: %s, Product: %s') % (
                            location.complete_name, product.display_name
                        )
                    )

    def _is_subcontract_negative_allowed(self):
        """Los productos con lista de materiales de subcontratación solo pueden quedar en negativo
        en la ubicación de subcontratación (o sus hijas), no en las bodegas propias."""
        self.ensure_one()
        location = self.location_id
        # is_subcontract() viene de mrp_subcontracting, que no es dependencia de este módulo
        if not hasattr(location, 'is_subcontract') or not location.is_subcontract():
            return False
        return any(bom.type == 'subcontract' for bom in self.product_id.bom_ids)
