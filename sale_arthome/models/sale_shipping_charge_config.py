# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import ValidationError


class SaleShippingChargeConfig(models.Model):
    _name = 'sale.shipping.charge.config'
    _description = "Shipping Conditions"
    _inherit = ['mail.thread']
    _check_company_auto = True
    _rec_name = 'company_id'
    _order = 'company_id'

    company_id = fields.Many2one(
        comodel_name='res.company',
        string="Company",
        required=True,
        index=True,
        default=lambda self: self.env.company,
        tracking=True,
    )
    currency_id = fields.Many2one(related='company_id.currency_id', string="Currency")
    active = fields.Boolean(default=True, tracking=True)
    date_start = fields.Date(
        string="Valid From",
        required=True,
        default=fields.Date.context_today,
        tracking=True,
        help="Only orders dated on or after this day get the automatic charges.",
    )
    amount_threshold = fields.Monetary(
        string="Order Value Threshold",
        currency_field='currency_id',
        tracking=True,
        help="Orders whose value is lower than this amount get the shipping charge.",
    )
    threshold_includes_tax = fields.Boolean(
        string="Threshold Includes Taxes",
        default=True,
        tracking=True,
        help="If set, the order value adds the taxes of the selected tax groups to the untaxed amount. "
             "Otherwise the untaxed amount is used.",
    )
    tax_group_ids = fields.Many2many(
        comodel_name='account.tax.group',
        string="Taxes Included in the Value",
        check_company=True,
        default=lambda self: self._default_tax_group_ids(),
        help="Only the taxes of these groups (e.g. VAT) are added to the order value; "
             "withholdings are left out.",
    )
    shipping_product_id = fields.Many2one(
        comodel_name='product.product',
        string="Shipping Product",
        check_company=True,
        domain="[('type', '=', 'service'), ('sale_ok', '=', True)]",
        tracking=True,
    )
    shipping_amount = fields.Monetary(
        string="Shipping Fee",
        currency_field='currency_id',
        tracking=True,
        help="Price of the shipping line, before taxes.",
    )
    length_threshold = fields.Float(
        string="Length Threshold (m)",
        digits='Product Unit',
        tracking=True,
        help="Orders whose total length is lower than this value get the operational charge.",
    )
    operational_product_id = fields.Many2one(
        comodel_name='product.product',
        string="Operational Charge Product",
        check_company=True,
        domain="[('type', '=', 'service'), ('sale_ok', '=', True)]",
        tracking=True,
    )
    operational_amount = fields.Monetary(
        string="Operational Charge Fee",
        currency_field='currency_id',
        tracking=True,
        help="Price of the operational and logistics charge line, before taxes.",
    )

    _unique_active_company = models.UniqueIndex(
        '(company_id) WHERE (active IS TRUE)',
        "There is already active shipping conditions for this company.",
    )

    @api.constrains('threshold_includes_tax', 'tax_group_ids')
    def _check_tax_group_ids(self):
        for config in self:
            if config.threshold_includes_tax and not config.tax_group_ids:
                raise ValidationError(self.env._(
                    "Select the tax groups (e.g. VAT) that are included in the order value."))

    @api.model
    def _default_tax_group_ids(self):
        return self.env.company.account_sale_tax_id.tax_group_id

    @api.model
    def _get_by_company(self, companies):
        configs = self.sudo().search([('company_id', 'in', companies.ids)])
        return {config.company_id: config for config in configs}
