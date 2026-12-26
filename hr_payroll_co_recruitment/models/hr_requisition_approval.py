# -*- coding: utf-8 -*-
from odoo import fields, models


class HrRequisitionApproval(models.Model):
    _name = 'hr.requisition.approval'
    _description = 'Aprobación de requisición de personal'
    _order = 'date, id'

    requisition_id = fields.Many2one(
        'hr.personnel.requisition', string='Requisición', required=True,
        ondelete='cascade', index=True, readonly=True)
    level = fields.Selection([
        ('requester', 'Solicitante'),
        ('hr', 'RH'),
        ('final', 'Aprobación final'),
    ], string='Nivel', required=True, readonly=True)
    user_id = fields.Many2one('res.users', string='Usuario', readonly=True)
    employee_id = fields.Many2one('hr.employee', string='Empleado', readonly=True)
    approver_name = fields.Char(string='Nombre', readonly=True)
    job_title = fields.Char(string='Cargo', readonly=True)
    date = fields.Datetime(string='Fecha y hora', default=fields.Datetime.now, readonly=True)
    decision = fields.Selection([
        ('submitted', 'Enviada'),
        ('approved', 'Aprobado'),
        ('returned', 'Devuelto'),
        ('rejected', 'Rechazado'),
    ], string='Decisión', required=True, readonly=True)
    comment = fields.Text(string='Comentario', readonly=True)
