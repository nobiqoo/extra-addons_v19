# -*- coding: utf-8 -*-
from odoo import fields, models


class HrPersonnelRequisitionAllowance(models.Model):
    """Catálogo de tipos de bono o auxilio que se eligen en la requisición."""
    _name = 'hr.personnel.requisition.allowance'
    _description = 'Tipo de bono o auxilio de requisición'
    _order = 'sequence, id'

    name = fields.Char(string='Bono o auxilio', required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(string='Activo', default=True)
    company_id = fields.Many2one('res.company', string='Compañía')
    description = fields.Text(string='Descripción')
