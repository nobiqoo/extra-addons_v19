# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    pila_operator_partner_id = fields.Many2one(
        related='company_id.pila_operator_partner_id', readonly=False)
    pila_journal_id = fields.Many2one(
        related='company_id.pila_journal_id', readonly=False)
    pila_rounding_tolerance = fields.Float(
        related='company_id.pila_rounding_tolerance', readonly=False)
    pila_rounding_expense_account_id = fields.Many2one(
        related='company_id.pila_rounding_expense_account_id', readonly=False)
    pila_rounding_income_account_id = fields.Many2one(
        related='company_id.pila_rounding_income_account_id', readonly=False)
    pila_higher_value_account_id = fields.Many2one(
        related='company_id.pila_higher_value_account_id', readonly=False)
    pila_late_interest_account_id = fields.Many2one(
        related='company_id.pila_late_interest_account_id', readonly=False)
    pila_employee_min_amount = fields.Float(
        related='company_id.pila_employee_min_amount', readonly=False)
    pila_employee_receivable_account_id = fields.Many2one(
        related='company_id.pila_employee_receivable_account_id', readonly=False)
    pila_employee_payable_account_id = fields.Many2one(
        related='company_id.pila_employee_payable_account_id', readonly=False)
    pila_deduction_novelty_type_id = fields.Many2one(
        related='company_id.pila_deduction_novelty_type_id', readonly=False)
    pila_refund_novelty_type_id = fields.Many2one(
        related='company_id.pila_refund_novelty_type_id', readonly=False)
    pila_include_prior_balances = fields.Boolean(
        related='company_id.pila_include_prior_balances', readonly=False)
    pila_allow_self_approval = fields.Boolean(
        related='company_id.pila_allow_self_approval', readonly=False)
    pila_employee_mail_template_id = fields.Many2one(
        related='company_id.pila_employee_mail_template_id', readonly=False)
