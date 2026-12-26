# -*- coding: utf-8 -*-
from odoo import api, fields, models


class HrJob(models.Model):
    _inherit = 'hr.job'

    arl_risk_id = fields.Many2one(
        'hr.contract.risk', string='Clase de riesgo ARL',
        help='Se propone en las requisiciones de personal de este puesto.')
    requisition_ids = fields.One2many(
        'hr.personnel.requisition', 'recruitment_job_id', string='Requisiciones')
    active_requisition_count = fields.Integer(
        string='Requisiciones activas', compute='_compute_active_requisition_count')

    @api.depends('requisition_ids.state')
    def _compute_active_requisition_count(self):
        for job in self:
            job.active_requisition_count = len(
                job.requisition_ids.filtered(lambda r: r.state == 'recruiting'))

    def _get_open_requisition(self):
        """Requisición más antigua en reclutamiento con cupos pendientes."""
        self.ensure_one()
        requisitions = self.env['hr.personnel.requisition'].sudo().search([
            ('recruitment_job_id', '=', self.id),
            ('state', '=', 'recruiting'),
        ], order='request_date, id')
        return requisitions.filtered(lambda r: r.hired_qty < r.vacancy_qty)[:1] or requisitions[:1]

    def action_view_requisitions(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id(
            'hr_payroll_co_recruitment.action_hr_personnel_requisition')
        action['domain'] = [('recruitment_job_id', '=', self.id)]
        action['context'] = {}
        return action
