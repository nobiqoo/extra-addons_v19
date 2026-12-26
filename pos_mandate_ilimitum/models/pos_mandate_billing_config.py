# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class PosMandateBillingConfig(models.Model):
    _name = 'pos.mandate.billing.config'
    _description = 'Mandate Invoicing Configuration'
    _rec_name = 'product_id'

    company_id = fields.Many2one(
        comodel_name='res.company',
        string='Company',
        required=True,
        default=lambda self: self.env.company,
    )
    journal_id = fields.Many2one(
        comodel_name='account.journal',
        string='Journal',
        required=True,
        domain="[('company_id', '=', company_id)]",
        help='Journal used for the autonomous heritage accounting entries.',
    )
    product_id = fields.Many2one(
        comodel_name='product.product',
        string='Product',
        required=True,
        domain="[('active', '=', True), ('mandate_invoicing', '=', True)]",
        help='Mandate-invoicing product that requires this accounting cross-entry.',
    )
    bridge_account_id = fields.Many2one(
        comodel_name='account.account',
        string='Collection Bridge Account',
        domain="[('company_ids', 'in', company_id), ('active', '=', True)]",
        help='Optional. Account that holds the collected amount of this product per third '
             'party until it is cleared against the output account. Without it, the '
             'amount is only cleared against the output account.',
    )
    output_account_id = fields.Many2one(
        comodel_name='account.account',
        string='Output Account',
        required=True,
        domain="[('company_ids', 'in', company_id), ('active', '=', True)]",
        help='Account linked to the autonomous heritage outputs for this product.',
    )

    _sql_constraints = [
        (
            'product_company_uniq',
            'unique(product_id, company_id)',
            'There is already a Mandate Invoicing Configuration for this product and company.',
        ),
    ]

    @api.constrains('bridge_account_id', 'output_account_id')
    def _check_accounts_are_reconcilable(self):
        for config in self:
            if config.bridge_account_id and not config.bridge_account_id.reconcile:
                raise ValidationError(_(
                    'The Collection Bridge Account (%s) must be reconcilable.',
                    config.bridge_account_id.display_name,
                ))
            if not config.output_account_id.reconcile:
                raise ValidationError(_(
                    'The Output Account (%s) must be reconcilable.',
                    config.output_account_id.display_name,
                ))
