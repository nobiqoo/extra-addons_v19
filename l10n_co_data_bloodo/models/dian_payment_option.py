# -*- coding: utf-8 -*-

from odoo import api, fields, models


class DianPaymentOptions(models.Model):
    _name = 'dian.payment.option'
    # En v19 name_search ya no usa _name_search: busca en display_name con estos
    # campos, para encontrar por código DIAN además del nombre.
    _rec_names_search = ['dian_code', 'name']
    _inherit=['mail.thread']
    _description = 'Opciones de pago DIAN'

    dian_code = fields.Char('DIAN code', tracking=True)
    name = fields.Char('Nombre', tracking=True)

    @api.depends('dian_code')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s%s' % (record.dian_code and '[%s] ' % record.dian_code or '', record.name)
