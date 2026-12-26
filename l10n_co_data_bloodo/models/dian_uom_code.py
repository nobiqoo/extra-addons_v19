# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class DianUomCode(models.Model):
    _name = 'dian.uom.code'
    _inherit = ['mail.thread']
    _description = 'Unidad de medida definida por la DIAN'
    # En v19 name_search ya no usa _name_search: busca en display_name con estos
    # campos, para encontrar por código DIAN además del nombre.
    _rec_names_search = ['dian_code', 'name']

    name = fields.Char('Nombre', tracking=True)
    dian_code = fields.Char('Código DIAN', tracking=True)

    @api.depends('dian_code')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s%s' % (record.dian_code and '[%s] ' % record.dian_code or '', record.name)
