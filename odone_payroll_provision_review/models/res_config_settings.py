# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    provision_tolerance_amount = fields.Float(related='company_id.provision_tolerance_amount', readonly=False)
    provision_tolerance_pct = fields.Float(related='company_id.provision_tolerance_pct', readonly=False)
    provision_batch_size = fields.Integer(related='company_id.provision_batch_size', readonly=False)
    provision_indemnity_mode = fields.Selection(related='company_id.provision_indemnity_mode', readonly=False)
    provision_ai_agent_id = fields.Many2one(related='company_id.provision_ai_agent_id', readonly=False)
    provision_ai_fallback_agent_ids = fields.Many2many(
        related='company_id.provision_ai_fallback_agent_ids', readonly=False)
    provision_ai_monthly_budget = fields.Float(related='company_id.provision_ai_monthly_budget', readonly=False)
    provision_ai_pseudonymize = fields.Boolean(related='company_id.provision_ai_pseudonymize', readonly=False)
    provision_ai_max_lessons = fields.Integer(related='company_id.provision_ai_max_lessons', readonly=False)
