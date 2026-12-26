# -*- coding: utf-8 -*-

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    purchase_import_tax = fields.Boolean(
        related="company_id.purchase_import_tax", readonly=False
    )
    purchase_import_type = fields.Selection(
        related="company_id.purchase_import_type", readonly=False
    )
    purchase_import_advanced = fields.Boolean(
        related="company_id.purchase_import_advanced", readonly=False
    )
    purchase_import_flow = fields.Selection(
        related="company_id.purchase_import_flow", readonly=False
    )
    purchase_import_close_partial = fields.Boolean(
        related="company_id.purchase_import_close_partial", readonly=False
    )
