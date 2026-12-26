# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCity(models.Model):
    _inherit = 'res.city'

    l10n_co_tax_municipality_ids = fields.One2many(
        'l10n_co.tax.municipality', 'city_id', 'Configuración de ICA y ReteICA')
    l10n_co_tax_municipality_count = fields.Integer(compute='_compute_l10n_co_tax_municipality_count')

    def _compute_l10n_co_tax_municipality_count(self):
        counts = dict(self.env['l10n_co.tax.municipality']._read_group(
            [('city_id', 'in', self.ids)], ['city_id'], ['__count']))
        for city in self:
            city.l10n_co_tax_municipality_count = counts.get(city, 0)

    def action_l10n_co_tax_municipality(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('l10n_co_tax_assistant_ai.action_l10n_co_tax_municipality')
        action['domain'] = [('city_id', '=', self.id)]
        action['context'] = {'default_city_id': self.id}
        return action
