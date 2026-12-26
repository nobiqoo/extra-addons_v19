# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountLoanLineCharge(models.Model):
    """Valor de un concepto de cobro en una cuota del plan de amortización."""
    _name = 'account.loan.line.charge'
    _description = 'Valor de concepto por cuota de préstamo'

    line_id = fields.Many2one('account.loan.line', string='Cuota', required=True, ondelete='cascade', index=True)
    loan_charge_id = fields.Many2one(
        'account.loan.charge', string='Concepto', required=True, ondelete='cascade', index=True)
    currency_id = fields.Many2one(related='line_id.currency_id')
    amount = fields.Monetary(string='Valor')

    _unique_line_charge = models.Constraint(
        'UNIQUE(line_id, loan_charge_id)',
        'Cada concepto solo puede tener un valor por cuota.',
    )
