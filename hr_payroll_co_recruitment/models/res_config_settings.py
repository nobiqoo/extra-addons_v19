# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    requisition_form_code = fields.Char(
        related='company_id.requisition_form_code', readonly=False)
    requisition_form_version = fields.Char(
        related='company_id.requisition_form_version', readonly=False)
    requisition_form_validity_date = fields.Date(
        related='company_id.requisition_form_validity_date', readonly=False)
    requisition_recruiter_id = fields.Many2one(
        related='company_id.requisition_recruiter_id', readonly=False)
    requisition_print_reason = fields.Boolean(
        related='company_id.requisition_print_reason', readonly=False)
    requisition_print_extra_info = fields.Boolean(
        related='company_id.requisition_print_extra_info', readonly=False)
    requisition_arthome_fields = fields.Boolean(
        related='company_id.requisition_arthome_fields', readonly=False)

    def action_open_requisition_sequence(self):
        sequence = self.env['hr.personnel.requisition']._get_sequence(self.company_id)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'ir.sequence',
            'res_id': sequence.id,
            'view_mode': 'form',
            'target': 'current',
        }
