# -*- coding: utf-8 -*-

from odoo import api, fields, models, _


class DianConceptType(models.Model):
    _name = 'dian.concept.type'
    _description = 'Tipo concepto DIAN'
    # En v19 name_search ya no usa _name_search: busca en display_name con estos
    # campos, para encontrar por código DIAN además del nombre.
    _rec_names_search = ['dian_code', 'name']

    name = fields.Char('Nombre')
    dian_code = fields.Char('Código DIAN')
    percentage = fields.Float('Porcentaje')
    type = fields.Selection([('dev', 'Devengos'),
                             ('ded', 'Deducciones'),
                             ('overtime', 'Horas extra')],
                            'Tipo')
    active = fields.Boolean('Activo',
                    default=True)
    
    @api.depends('type', 'dian_code', 'name')
    def _compute_display_name(self):
        res = []
        for record in self:
            typec = {
                'dev': 'DEV',
                'ded': 'DED',
                'overtime': 'EXT'
            }
            name = u'[%s-%s] %s' % (
                typec.get(record.type, ''),
                record.dian_code or '',
                record.name)
            record.display_name = name
