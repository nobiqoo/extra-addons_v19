# -*- coding: utf-8 -*-

from odoo import api, fields, models


class ProductCategory(models.Model):
    _inherit = 'product.category'

    business_line_ids = fields.Many2many(
        comodel_name='sale.business.line',
        relation='sale_business_line_product_category_rel',
        column1='category_id',
        column2='business_line_id',
        string='Business Lines',
        groups='sales_team.group_sale_manager,account.group_account_manager',
    )
    business_line_resolved_ids = fields.Many2many(
        comodel_name='sale.business.line',
        relation='product_category_business_line_resolved_rel',
        column1='category_id',
        column2='business_line_id',
        string='Effective Business Lines',
        compute='_compute_business_line_resolved_ids',
        store=True,
        recursive=True,
        help="Business lines of the category or, if empty, of its closest parent with business lines.",
    )

    @api.depends('business_line_ids', 'parent_id.business_line_resolved_ids')
    def _compute_business_line_resolved_ids(self):
        for category in self:
            category.business_line_resolved_ids = (
                category.business_line_ids or category.parent_id.business_line_resolved_ids
            )
