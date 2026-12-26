# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    partner_approval_enabled = fields.Boolean(
        'Aprobación de terceros',
        help='El tercero nuevo queda "Por aprobar" y no se puede usar en ventas, compras, facturas ni '
             'pagos hasta que lo aprueben.')
    partner_approval_category_id = fields.Many2one(
        'approval.category', 'Tipo de aprobación de terceros',
        domain=[('approval_type', '=', 'partner')],
        default=lambda self: self.env.ref('odone_partner_approval.approval_category_partner', raise_if_not_found=False),
        help='Tipo de aprobación de la app Aprobaciones: allí se configuran los aprobadores, el mínimo y el orden.')
    partner_approval_auto_request = fields.Boolean(
        'Solicitar la aprobación al crear el tercero', default=True)
    sagrilaft_enabled = fields.Boolean(
        'SAGRILAFT',
        help='Documentos SAGRILAFT por tercero; mientras falte uno obligatorio o esté vencido no se puede aprobar.')
