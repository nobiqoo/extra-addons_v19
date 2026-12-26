# -*- coding: utf-8 -*-

from odoo import api, fields, models


class IdentificationType(models.Model):
    _inherit = 'l10n_latam.identification.type'
    # En v19 name_search ya no usa _name_search: busca en display_name con estos
    # campos, para encontrar por código DIAN además del nombre.
    _rec_names_search = ['dian_code', 'name']

    dian_code = fields.Char('Código DIAN')

    @api.depends('dian_code')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s%s' % (record.dian_code and '[%s] ' % record.dian_code or '', record.name)
