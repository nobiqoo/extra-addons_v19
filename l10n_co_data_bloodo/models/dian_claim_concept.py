# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class DianClaimConcept(models.Model):
    _name = 'dian.claim.concept'
    _inherit = ['mail.thread']
    _description = 'DIAN claim concepts'
    # En v19 name_search ya no usa _name_search: busca en display_name con estos
    # campos, para encontrar por código DIAN además del nombre.
    _rec_names_search = ['dian_code', 'name']

    name = fields.Char('Name', tracking=True)
    dian_code = fields.Char('DIAN code', tracking=True)
    
    @api.depends('dian_code')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s%s' % (record.dian_code and '[%s] ' % record.dian_code or '', record.name)
