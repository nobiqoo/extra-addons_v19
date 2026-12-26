# -*- coding: utf-8 -*-
from odoo import fields, models


class HrWorkLocation(models.Model):
    _inherit = 'hr.work.location'

    requires_detail = fields.Boolean(
        string='Requiere detalle',
        help='En la requisición de personal exige indicar dónde se desempeñará el trabajo.')
