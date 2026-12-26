from odoo import models, fields

class SaleSeller(models.Model):
    _name = 'sale.seller'
    _description = 'Seller'

    name = fields.Char(string="Name", required=True)
