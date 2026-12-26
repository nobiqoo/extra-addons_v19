# -*- coding: utf-8 -*-
from odoo import fields, models


class ResUsers(models.Model):
    _inherit = 'res.users'

    pila_approval_limit = fields.Float(
        string='Monto máximo de aprobación PILA',
        help='Si es mayor que cero y el pago PILA lo supera, se exige un '
             'segundo aprobador.')
