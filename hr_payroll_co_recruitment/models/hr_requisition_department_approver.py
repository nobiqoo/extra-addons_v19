# -*- coding: utf-8 -*-
from odoo import api, fields, models


class HrRequisitionDepartmentApprover(models.Model):
    _name = 'hr.requisition.department.approver'
    _description = 'Aprobador de requisición por área'
    _order = 'department_id, sequence, id'

    department_id = fields.Many2one(
        'hr.department', string='Área', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(string='Orden', default=1, required=True)
    user_id = fields.Many2one(
        'res.users', string='Aprobador', required=True,
        domain=lambda self: [
            ('share', '=', False),
            ('all_group_ids', 'in', self.env.ref(
                'hr_payroll_co_recruitment.group_requisition_approver').id),
        ])
    job_title = fields.Char(string='Cargo', compute='_compute_job_title')

    _department_user_uniq = models.Constraint(
        'UNIQUE (department_id, user_id)',
        'El aprobador ya está registrado en esta área.',
    )

    @api.depends('user_id')
    def _compute_job_title(self):
        for line in self:
            line.job_title = line.user_id._requisition_job_title()


class HrRequisitionFinalApprover(models.Model):
    _name = 'hr.requisition.final.approver'
    _description = 'Aprobador final de una requisición'
    _order = 'sequence, id'

    requisition_id = fields.Many2one(
        'hr.personnel.requisition', string='Requisición', required=True,
        ondelete='cascade', index=True)
    sequence = fields.Integer(string='Orden', default=1)
    user_id = fields.Many2one('res.users', string='Aprobador', required=True)
    job_title = fields.Char(string='Cargo')
    approved = fields.Boolean(string='Aprobado', readonly=True)


class ResUsers(models.Model):
    _inherit = 'res.users'

    def _requisition_job_title(self):
        # Vacío en líneas nuevas que aún no tienen aprobador (onchange del formulario)
        if not self:
            return ''
        self.ensure_one()
        employee = self.sudo().employee_id
        return employee.job_title or employee.job_id.name or ''
