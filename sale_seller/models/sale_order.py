from odoo import models, fields

class SaleOrder(models.Model):
    _inherit = 'sale.order'

    seller_id = fields.Many2one('sale.seller', string="Seller")
