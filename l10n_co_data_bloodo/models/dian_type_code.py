# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class DianTypeCode(models.Model):
    _name = 'dian.type_code'
    _inherit = ['mail.thread']
    _description = 'Representaciones, Obligaciones, Aduanas y ' \
                    'Establecimientos definidos por la DIAN'
    # En v19 name_search ya no usa _name_search: busca en display_name con estos
    # campos, para encontrar por código DIAN además del nombre.
    _rec_names_search = ['dian_code', 'name']

    dian_code = fields.Char('Código DIAN',
                    required=True,
                    tracking=True)
    name = fields.Char('Descripción',
                    required=True,
                    tracking=True)
    type = fields.Selection(
                    [('representation', 'Representation'),
                     ('obligation', 'Obligation'),
                     ('customs', 'Customs'),
                     ('establishment', 'Establishment')],
                    'Tipo',
                    required=True,
                    tracking=True)
    is_required_dian = fields.Boolean('Vigente para FE',
                    tracking=True)

    @api.depends('dian_code')
    def _compute_display_name(self):
        for record in self:
            record.display_name = '%s%s' % (record.dian_code and '[%s] ' % record.dian_code or '', record.name)
