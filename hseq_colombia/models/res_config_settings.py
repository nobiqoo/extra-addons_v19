# -*- coding: utf-8 -*-
"""Ajustes de HSEQ Colombia (SST, Calidad ISO 9001 y Ambiental ISO 14001).

Los valores se guardan en la compañía activa; aquí solo se editan.
"""
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # SST / SG-SST
    hse_responsible_id = fields.Many2one(related='company_id.hse_responsible_id', readonly=False)
    hse_responsible_course_ok = fields.Boolean(related='company_id.hse_responsible_course_ok')
    hse_permit_require_medical = fields.Boolean(related='company_id.hse_permit_require_medical', readonly=False)
    hse_permit_require_certifications = fields.Boolean(related='company_id.hse_permit_require_certifications',
                                                       readonly=False)
    hse_max_driving_hours = fields.Float(related='company_id.hse_max_driving_hours', readonly=False)
    hse_sds_review_years = fields.Integer(related='company_id.hse_sds_review_years', readonly=False)
    hse_block_contractor_payments = fields.Boolean(related='company_id.hse_block_contractor_payments',
                                                   readonly=False)
    # Calidad ISO 9001
    qms_manager_id = fields.Many2one(related='company_id.qms_manager_id', readonly=False)
    qms_scope = fields.Text(related='company_id.qms_scope', readonly=False)
    qms_supplier_approved_score = fields.Float(related='company_id.qms_supplier_approved_score', readonly=False)
    qms_supplier_conditional_score = fields.Float(related='company_id.qms_supplier_conditional_score',
                                                  readonly=False)
    qms_supplier_reeval_months = fields.Integer(related='company_id.qms_supplier_reeval_months', readonly=False)
    qms_block_rejected_suppliers = fields.Boolean(related='company_id.qms_block_rejected_suppliers', readonly=False)
    qms_require_sale_review = fields.Boolean(related='company_id.qms_require_sale_review', readonly=False)
    qms_complaint_days = fields.Integer(related='company_id.qms_complaint_days', readonly=False)
    qms_suggestion_days = fields.Integer(related='company_id.qms_suggestion_days', readonly=False)
    qms_satisfaction_survey_id = fields.Many2one(related='company_id.qms_satisfaction_survey_id', readonly=False)
    qms_pnc_recurrence_days = fields.Integer(related='company_id.qms_pnc_recurrence_days', readonly=False)
    qms_pnc_recurrence_count = fields.Integer(related='company_id.qms_pnc_recurrence_count', readonly=False)
    qms_calibration_notice_days = fields.Integer(related='company_id.qms_calibration_notice_days', readonly=False)
    # Ambiental ISO 14001
    ems_manager_id = fields.Many2one(related='company_id.ems_manager_id', readonly=False)
    ems_scope = fields.Text(related='company_id.ems_scope', readonly=False)
    ems_significance_threshold = fields.Integer(related='company_id.ems_significance_threshold', readonly=False)
    ems_respel_registration = fields.Char(related='company_id.ems_respel_registration', readonly=False)
    ems_respel_authority_id = fields.Many2one(related='company_id.ems_respel_authority_id', readonly=False)
    ems_respel_monthly_avg = fields.Float(related='company_id.ems_respel_monthly_avg')
    ems_generator_category = fields.Selection(related='company_id.ems_generator_category')
