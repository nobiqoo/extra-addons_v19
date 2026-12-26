# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    partner_approval_enabled = fields.Boolean(related='company_id.partner_approval_enabled', readonly=False)
    partner_approval_category_id = fields.Many2one(related='company_id.partner_approval_category_id', readonly=False)
    partner_approval_auto_request = fields.Boolean(related='company_id.partner_approval_auto_request', readonly=False)
    sagrilaft_enabled = fields.Boolean(related='company_id.sagrilaft_enabled', readonly=False)
