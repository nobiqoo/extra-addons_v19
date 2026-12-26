# -*- coding: utf-8 -*-

from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    budget_line_ids = fields.One2many(
        'res.partner.budget.line',
        'partner_id',
        string='Presupuestos'
    )
