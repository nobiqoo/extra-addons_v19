# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountLoanInstallmentPostWizard(models.TransientModel):
    _name = 'account.loan.installment.post.wizard'
    _description = 'Causar cuota de préstamo'

    line_id = fields.Many2one('account.loan.line', string='Cuota', required=True, readonly=True)
    loan_id = fields.Many2one(related='line_id.loan_id')
    currency_id = fields.Many2one(related='line_id.currency_id')
    partner_id = fields.Many2one(related='loan_id.partner_id', string='Entidad financiera')
    due_date = fields.Date(related='line_id.date', string='Vencimiento')
    principal = fields.Monetary(related='line_id.principal', string='Capital')
    interest = fields.Monetary(related='line_id.interest', string='Intereses')
    charges_amount = fields.Monetary(related='line_id.charges_amount', string='Otros cobros')
    vat_amount = fields.Monetary(related='line_id.vat_amount', string='IVA')
    total_amount = fields.Monetary(related='line_id.total_amount', string='Total cuota')
    date = fields.Date(string='Fecha contable', required=True, default=fields.Date.context_today)

    def action_post(self):
        self.ensure_one()
        self.line_id._post_installment(self.date)
        return {'type': 'ir.actions.act_window_close'}
