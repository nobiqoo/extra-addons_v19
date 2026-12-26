# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    dp_ai_enabled = fields.Boolean(related='company_id.dp_ai_enabled', readonly=False)
    dp_ai_auto_investigate = fields.Boolean(related='company_id.dp_ai_auto_investigate', readonly=False)
    dp_ai_agent_id = fields.Many2one(related='company_id.dp_ai_agent_id', readonly=False)
    dp_ai_user_id = fields.Many2one(related='company_id.dp_ai_user_id', readonly=False)
    dp_ai_monthly_token_cap = fields.Integer(related='company_id.dp_ai_monthly_token_cap', readonly=False)
    dp_ai_escalation_days = fields.Integer(related='company_id.dp_ai_escalation_days', readonly=False)
    dp_ai_batch_size = fields.Integer(related='company_id.dp_ai_batch_size', readonly=False)
    dp_ai_tokens_this_month = fields.Integer(related='company_id.dp_ai_tokens_this_month')
    dp_ai_acceptance_rate = fields.Float(related='company_id.dp_ai_acceptance_rate')
