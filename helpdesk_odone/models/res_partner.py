# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    customer_priority = fields.Integer(
        string='Prioridad de cliente', default=0,
        help='Nivel de prioridad de este cliente para el área de soporte '
             '(a mayor número, mayor prioridad). Es un valor abierto.')
    customer_support_notes = fields.Html(
        string='Detalles de soporte',
        help='Detalles importantes sobre el cliente y el servicio de soporte.')

    def action_open_customer_priority_form(self):
        self.ensure_one()
        form_view = self.env.ref(
            'helpdesk_odone.view_partner_form_customer_priority_detail')
        return {
            'type': 'ir.actions.act_window',
            'name': self.display_name,
            'res_model': 'res.partner',
            'res_id': self.id,
            'view_mode': 'form',
            'views': [(form_view.id, 'form')],
            'target': 'current',
        }
