# -*- coding: utf-8 -*-

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    purchase_report_observations = fields.Text(
        string='Purchase Order Observations',
        help='Printed on every purchase order PDF of this company, below the order observations.',
    )
