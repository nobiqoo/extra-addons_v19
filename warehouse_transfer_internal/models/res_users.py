# -*- coding: utf-8 -*-
from odoo import models, fields


class ResUsers(models.Model):
    _inherit = 'res.users'

    allowed_warehouse_ids = fields.Many2many(
        'stock.warehouse',
        string='Almacenes Asignados',
        help='Almacenes de origen permitidos para este usuario en transferencias internas.',
    )
