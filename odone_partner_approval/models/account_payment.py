# -*- coding: utf-8 -*-
from odoo import _, models
from odoo.exceptions import UserError


class AccountPayment(models.Model):
    _inherit = 'account.payment'

    def action_post(self):
        for payment in self.filtered('partner_id'):
            scope = 'sale' if payment.partner_type == 'customer' else 'purchase'
            payment.partner_id._check_partner_approved(scope, _('el pago %s', payment.name or ''))
            # A new or changed bank account is trusted by an authorized user before paying to it
            if (self.env.company.partner_approval_enabled and payment.payment_type == 'outbound'
                    and payment.partner_bank_id and not payment.partner_bank_id.allow_out_payment):
                raise UserError(_(
                    'La cuenta bancaria %(account)s de %(partner)s no está validada: un usuario autorizado debe '
                    'marcarla como de confianza antes de pagarle.',
                    account=payment.partner_bank_id.display_name, partner=payment.partner_id.display_name))
        return super().action_post()
