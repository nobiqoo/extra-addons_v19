# -*- coding: utf-8 -*-
from odoo import api, fields, models

from ..utils import ai_compatible


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    rut_ai_agent_id = fields.Many2one(related='company_id.rut_ai_agent_id', readonly=False)
    rut_ai_connection = fields.Selection(related='company_id.rut_ai_connection', readonly=False)
    rut_ai_provider = fields.Selection(related='company_id.rut_ai_provider', readonly=False)
    rut_ai_base_url = fields.Char(related='company_id.rut_ai_base_url', readonly=False)
    rut_ai_model = fields.Char(related='company_id.rut_ai_model', readonly=False)
    rut_ai_api_key = fields.Char(related='company_id.rut_ai_api_key', readonly=False, groups='base.group_system')
    rut_validity_months = fields.Integer(related='company_id.rut_validity_months', readonly=False)
    rut_address_format = fields.Boolean(related='company_id.rut_address_format', readonly=False)
    bank_certificate_validity_days = fields.Integer(related='company_id.bank_certificate_validity_days', readonly=False)

    @api.onchange('rut_ai_provider')
    def _onchange_rut_ai_provider(self):
        url = ai_compatible.PRESETS.get(self.rut_ai_provider, ('', ''))[1]
        if url:
            self.rut_ai_base_url = url

    def action_rut_ai_test(self):
        self.execute()
        return self.company_id.action_rut_ai_test()
