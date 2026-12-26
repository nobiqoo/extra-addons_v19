# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    gf_discount_rate = fields.Float(related='company_id.gf_discount_rate', readonly=False)
    gf_equity_cost = fields.Float(related='company_id.gf_equity_cost', readonly=False)
    gf_tax_rate = fields.Float(related='company_id.gf_tax_rate', readonly=False)
    gf_min_cash = fields.Monetary(related='company_id.gf_min_cash', readonly=False)
    gf_ebitda_multiple = fields.Float(related='company_id.gf_ebitda_multiple', readonly=False)
    gf_credit_sales_pct = fields.Float(related='company_id.gf_credit_sales_pct', readonly=False)
    gf_share_price = fields.Float(related='company_id.gf_share_price', readonly=False)
    gf_share_count = fields.Float(related='company_id.gf_share_count', readonly=False)
    gf_z_version = fields.Selection(related='company_id.gf_z_version', readonly=False)
    gf_excluded_journal_ids = fields.Many2many(related='company_id.gf_excluded_journal_ids', readonly=False)
    gf_weight_liquidity = fields.Float(related='company_id.gf_weight_liquidity', readonly=False)
    gf_weight_profitability = fields.Float(related='company_id.gf_weight_profitability', readonly=False)
    gf_weight_debt = fields.Float(related='company_id.gf_weight_debt', readonly=False)
    gf_weight_management = fields.Float(related='company_id.gf_weight_management', readonly=False)
    gf_weight_risk = fields.Float(related='company_id.gf_weight_risk', readonly=False)
    gf_payroll_cash_factor = fields.Float(related='company_id.gf_payroll_cash_factor', readonly=False)
    gf_payroll_frequency = fields.Selection(related='company_id.gf_payroll_frequency', readonly=False)
    gf_uncollectible_days = fields.Integer(related='company_id.gf_uncollectible_days', readonly=False)
    gf_budget_trm = fields.Float(related='company_id.gf_budget_trm', readonly=False)
    gf_landed_cost_pct = fields.Float(related='company_id.gf_landed_cost_pct', readonly=False)
    gf_import_cost_share = fields.Float(related='company_id.gf_import_cost_share', readonly=False)
    gf_target_margin = fields.Float(related='company_id.gf_target_margin', readonly=False)
    gf_slow_moving_days = fields.Integer(related='company_id.gf_slow_moving_days', readonly=False)
    gf_high_coverage_days = fields.Integer(related='company_id.gf_high_coverage_days', readonly=False)
    gf_review_days = fields.Integer(related='company_id.gf_review_days', readonly=False)
    gf_service_level_z = fields.Float(related='company_id.gf_service_level_z', readonly=False)
    gf_alert_user_ids = fields.Many2many(related='company_id.gf_alert_user_ids', readonly=False)
    gf_alert_on_attention = fields.Boolean(related='company_id.gf_alert_on_attention', readonly=False)
    gf_anomaly_pct = fields.Float(related='company_id.gf_anomaly_pct', readonly=False)
    gf_weekly_summary = fields.Boolean(related='company_id.gf_weekly_summary', readonly=False)
    gf_ai_limit_company = fields.Integer(related='company_id.gf_ai_limit_company', readonly=False)
    gf_ai_limit_user = fields.Integer(related='company_id.gf_ai_limit_user', readonly=False)
    gf_cube_last_build = fields.Datetime(related='company_id.gf_cube_last_build')

    def action_gf_rebuild_cube(self):
        self.env['gf.cube.line']._rebuild(self.company_id, full=True)
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': 'success', 'message': self.env._("Cubo financiero recalculado."), 'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'}},
        }
