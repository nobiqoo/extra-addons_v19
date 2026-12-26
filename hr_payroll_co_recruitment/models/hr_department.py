# -*- coding: utf-8 -*-
from odoo import fields, models

APPROVAL_MODES = [
    ('all', 'Todos'),
    ('any', 'Cualquiera'),
    ('sequence', 'En orden'),
]


class HrDepartment(models.Model):
    _inherit = 'hr.department'

    requisition_approver_ids = fields.One2many(
        'hr.requisition.department.approver', 'department_id',
        string='Aprobadores de requisición')
    requisition_approval_mode = fields.Selection(
        APPROVAL_MODES, string='Modo de aprobación de requisiciones',
        default='all', required=True)

    def _get_requisition_approvers(self, exclude_user=None):
        """Aprobadores de requisición del área: los configurados en el área o,
        si no hay, los del área padre. Excluye al solicitante (no se aprueba a
        sí mismo). Devuelve (líneas, modo) o (vacío, False)."""
        exclude_user = exclude_user or self.env['res.users']
        department = self
        while department:
            lines = department.requisition_approver_ids.filtered(
                lambda line: line.user_id and line.user_id != exclude_user)
            if lines:
                return lines.sorted('sequence'), department.requisition_approval_mode
            department = department.parent_id
        return self.env['hr.requisition.department.approver'], False
