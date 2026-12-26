# -*- coding: utf-8 -*-

from odoo import models


class PurchaseImport(models.Model):
    _inherit = 'purchase.import'

    def action_open_lot_import_arthome(self):
        """El cargue de lotes de la importación ahora es de purchase_import: se conserva el nombre por compatibilidad."""
        return self.action_open_lot_import()
