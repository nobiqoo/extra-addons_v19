# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class SaleBusinessLine(models.Model):
    _name = 'sale.business.line'
    _description = 'Sales Business Line'
    _order = 'sequence, id'
    _check_company_auto = True

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        comodel_name='res.company',
        default=lambda self: self.env.company,
        index=True,
    )
    analytic_account_id = fields.Many2one(
        comodel_name='account.analytic.account',
        string='Cost Center',
        required=True,
        check_company=True,
        ondelete='restrict',
    )
    analytic_plan_id = fields.Many2one(
        related='analytic_account_id.root_plan_id',
        string='Analytic Plan',
    )
    is_generic = fields.Boolean(
        string='Generic Line',
        help="When a sale matches several authorized lines of the salesperson, "
             "specific lines take priority over generic ones.",
    )
    category_ids = fields.Many2many(
        comodel_name='product.category',
        relation='sale_business_line_product_category_rel',
        column1='business_line_id',
        column2='category_id',
        string='Product Categories',
        help="Subcategories inherit this mapping unless they define their own business lines.",
    )

    _unique_analytic_account = models.Constraint(
        'UNIQUE(analytic_account_id)',
        'Each cost center can only be linked to one business line.',
    )

    @api.constrains('analytic_account_id', 'company_id', 'active')
    def _check_single_analytic_plan(self):
        """Exige que todas las líneas de una compañía usen el mismo plan analítico raíz."""
        all_lines = self.search([])
        shared_lines = all_lines.filtered(lambda bl: not bl.company_id)
        groups = [shared_lines | all_lines.filtered(lambda bl: bl.company_id == company)
                  for company in all_lines.company_id] or [shared_lines]
        if any(len(lines.analytic_account_id.root_plan_id) > 1 for lines in groups):
            raise ValidationError(self.env._(
                "All business lines must use cost centers of the same analytic plan."
            ))

    @api.model
    def _get_cost_center_account_ids(self):
        """Devuelve los ids de las cuentas analíticas usadas por cualquier línea de negocio."""
        return set(self.with_context(active_test=False).sudo().search([]).analytic_account_id.ids)
