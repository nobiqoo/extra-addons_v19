# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountLoanChargeType(models.Model):
    """Catálogo de conceptos de cobro bancario (comisiones, seguros, GMF...)."""
    _name = 'account.loan.charge.type'
    _description = 'Concepto de cobro bancario de préstamos'
    _order = 'sequence, name'

    sequence = fields.Integer(default=10)
    name = fields.Char(string='Concepto', required=True, translate=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    account_id = fields.Many2one(
        'account.account', string='Cuenta contable', required=True,
        check_company=True, domain="[('account_type', 'not in', ('asset_receivable', 'liability_payable', 'off_balance'))]")
    amount_type = fields.Selection(
        [('fixed', 'Fijo'), ('variable', 'Variable')],
        string='Tipo', required=True, default='variable')
    fixed_amount = fields.Monetary(string='Valor fijo')
    has_vat = fields.Boolean(string='Genera IVA')
    vat_percent = fields.Float(string='% IVA', default=19.0)
    apply_on = fields.Selection(
        [('installment', 'En la cuota'), ('disbursement', 'En el desembolso'), ('both', 'Ambos')],
        string='Se cobra', required=True, default='installment')
    note = fields.Text(string='Notas')
