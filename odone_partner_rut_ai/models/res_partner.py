# -*- coding: utf-8 -*-
from odoo import _, fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    rut_date = fields.Date(
        'Fecha del RUT', tracking=True, copy=False,
        help='Fecha de generación del PDF del RUT con el que se crearon o actualizaron los datos fiscales.')

    def action_update_from_rut(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Actualizar con RUT'),
            'res_model': 'rut.partner.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_mode': 'update',
                'default_partner_id': self.id,
                'dialog_size': 'extra-large',
            },
        }

    def action_bank_certificate(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Cuenta bancaria desde el certificado'),
            'res_model': 'rut.bank.certificate.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_partner_id': self.commercial_partner_id.id},
        }
