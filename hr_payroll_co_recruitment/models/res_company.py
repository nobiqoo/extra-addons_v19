# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    requisition_form_code = fields.Char(
        string='Código del formato de requisición', default='RH-F-008')
    requisition_form_version = fields.Char(
        string='Versión del formato de requisición', default='3')
    requisition_form_validity_date = fields.Date(
        string='Vigencia del formato de requisición',
        default=lambda self: fields.Date.to_date('2023-07-10'))
    requisition_recruiter_id = fields.Many2one(
        'res.users', string='Reclutador por defecto de requisiciones')
    requisition_print_reason = fields.Boolean(
        string='Imprimir motivo de la requisición', default=True)
    requisition_print_extra_info = fields.Boolean(
        string='Imprimir información adicional del formulario')
    requisition_arthome_fields = fields.Boolean(
        string='Salario aprobado y comisiones en la requisición',
        help='Exclusivo Art Home Textil: muestra en la requisición el Salario aprobado por RH y los datos '
             'de comisiones del asesor, y los lleva al empleado y al contrato al contratar.')
