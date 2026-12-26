# -*- coding: utf-8 -*-
from odoo import fields, models


class StockWarehouse(models.Model):
    _inherit = 'stock.warehouse'

    reservation_responsible_id = fields.Many2one(
        'res.users', string="Responsable de despachos",
        domain="[('share', '=', False), ('company_ids', 'in', company_id)]",
        help="Recibe la actividad de gestionar el despacho de los pedidos con productos reservados en este "
             "almacén cuando la transferencia no tiene responsable.")
