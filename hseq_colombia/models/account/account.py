# -*- coding: utf-8 -*-
"""Decreto 1072 de 2015, art. 2.2.4.6.28, y Ley 789 de 2002, art. 50: antes de pagar a un contratista
se verifica el pago de aportes al Sistema de Seguridad Social Integral."""
from odoo import fields, models
from odoo.exceptions import UserError


def _check_contractor(partner, company, day):
    partner = partner.commercial_partner_id
    if not (company.hse_block_contractor_payments and partner.hse_is_contractor):
        return
    issues = partner._hse_contractor_company_issues(day, payment=True, company=company)
    if issues:
        raise UserError(partner.env._('No se puede pagar ni causar a %(partner)s hasta resolver los pendientes de SST:\n- %(issues)s',
                          partner=partner.name, issues='\n- '.join(issues)))


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        for move in self.filtered(lambda m: m.move_type in ('in_invoice', 'in_receipt')):
            _check_contractor(move.partner_id, move.company_id, move.invoice_date or fields.Date.context_today(move))
        return super()._post(soft=soft)


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def action_post(self):
        for payment in self.filtered(lambda p: p.payment_type == 'outbound' and p.partner_type == 'supplier'):
            _check_contractor(payment.partner_id, payment.company_id, payment.date)
        return super().action_post()
