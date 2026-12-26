# -*- coding: utf-8 -*-

from odoo import models, fields, api

class ResPartner(models.Model):
    _inherit = 'res.partner'

    account_type = fields.Selection(
        selection=[
            ('saving', 'Saving'),
            ('current', 'Current'),
        ],
        string='Account type',
        default='saving'
    )

    use_partner_credit_limit = fields.Boolean(
        string='Partner Limit',
        groups='account.group_account_invoice,account.group_account_readonly,account_baseline.group_allow_res_partner',
        compute=False,
        inverse=False,
        store=True,
        help='Set a value greater than 0.0 to activate a credit limit check'
    )
    credit_limit = fields.Float(
        string='Credit Limit', help='Credit limit specific to this partner.',
        groups='account.group_account_invoice,account.group_account_readonly,account_baseline.group_allow_res_partner',
        company_dependent=True, copy=False, readonly=False)

    @api.model
    def _credit_search(self, operator, operand):
        return self._asset_difference_search('asset_receivable', operator, operand)

    credit = fields.Monetary(compute='_credit_debit_get', search=_credit_search,
        string='Total Receivable', help="Total amount this customer owes you.",
        groups='account.group_account_invoice,account.group_account_readonly,account_baseline.group_allow_res_partner')
