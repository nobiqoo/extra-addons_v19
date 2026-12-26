# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    hr_ai_onboarding_agent_id = fields.Many2one(related='company_id.hr_ai_onboarding_agent_id', readonly=False)
    hr_ai_onboarding_threshold = fields.Float(related='company_id.hr_ai_onboarding_threshold', readonly=False)
    hr_ai_onboarding_stage_id = fields.Many2one(related='company_id.hr_ai_onboarding_stage_id', readonly=False)
