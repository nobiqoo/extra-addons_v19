# -*- coding: utf-8 -*-
from odoo import fields, models


class ResPartner(models.Model):
    _inherit = 'res.partner'

    hse_is_arl = fields.Boolean('Es ARL')
    hse_is_ips = fields.Boolean('Es IPS de salud ocupacional')
