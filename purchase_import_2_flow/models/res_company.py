# -*- coding: utf-8 -*-

from odoo import api, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    @api.model
    def _purchase_import_2_flow_migrate(self):
        """El flujo por recepción ahora vive en purchase_import: las bases que tenían este
        módulo lo conservan activando ese flujo en todas sus compañías."""
        self.search([]).write({'purchase_import_advanced': True, 'purchase_import_flow': 'picking'})
