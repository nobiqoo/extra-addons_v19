# -*- coding: utf-8 -*-
from odoo import api, fields, models


class IpcYear(models.Model):
    _name = 'ipc.year'
    _description = 'IPC Anual'
    _order = 'year desc'
    _rec_name = 'year'

    year = fields.Integer(string='Año', required=True)
    percentage = fields.Float(string='IPC (%)', required=True, digits=(5, 2))

    _year_uniq = models.Constraint(
        'unique(year)',
        'Ya existe un registro de IPC para este año.',
    )

    @api.depends('year', 'percentage')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "IPC %s (%s%%)" % (rec.year, rec.percentage)
