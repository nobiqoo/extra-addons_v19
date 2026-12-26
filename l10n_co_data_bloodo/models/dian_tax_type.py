# -*- coding: utf-8 -*-

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class DianTaxType(models.Model):
    _name = 'dian.tax.type'
    _inherit = ['mail.thread']
    _description = 'Tipo de impuesto DIAN'
    # En v19 name_search ya no usa _name_search: busca en display_name con estos
    # campos, para encontrar por código DIAN además del nombre.
    _rec_names_search = ['dian_code', 'name']

    name = fields.Char('Nombre',
                    tracking=True)
    description = fields.Char('Descripción',
                    tracking=True)
    dian_code = fields.Char('Código DIAN',
                    required=True,
                    tracking=True)
    retention = fields.Boolean('Retención',
                    tracking=True)
    active = fields.Boolean('Activo',
                    default=True,
                    tracking=True)

    @api.depends('dian_code')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s%s' % (record.dian_code and '[%s] ' % record.dian_code or '', record.name)
