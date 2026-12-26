# -*- coding: utf-8 -*-

from odoo import models, fields


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    project_auto_phases = fields.Boolean(
        related='company_id.project_auto_phases',
        readonly=False,
    )
    planning_support_reserve = fields.Float(
        related='company_id.planning_support_reserve',
        readonly=False,
    )
    timesheet_registration_threshold = fields.Float(
        related='company_id.timesheet_registration_threshold',
        readonly=False,
    )
    pmo_summary_user_ids = fields.Many2many(
        related='company_id.pmo_summary_user_ids',
        readonly=False,
    )
    planning_overload_threshold = fields.Float(
        related='company_id.planning_overload_threshold',
        readonly=False,
    )
    planning_score_seniority_weight = fields.Float(
        related='company_id.planning_score_seniority_weight',
        readonly=False,
    )
    planning_score_continuity_weight = fields.Float(
        related='company_id.planning_score_continuity_weight',
        readonly=False,
    )
    planning_score_cost_weight = fields.Float(
        related='company_id.planning_score_cost_weight',
        readonly=False,
    )
    planning_calendar_bridge = fields.Boolean(
        string='Enviar sesiones al calendario',
        config_parameter='project_odone.calendar_bridge',
    )
