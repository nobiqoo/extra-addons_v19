# -*- coding: utf-8 -*-

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    purchase_report_observations = fields.Text(
        related='company_id.purchase_report_observations',
        readonly=False,
    )
