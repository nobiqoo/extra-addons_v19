# -*- coding: utf-8 -*-
from odoo import fields, models


class AccountVoucher(models.Model):
    _inherit = 'account.voucher'

    pila_payment_id = fields.Many2one(
        comodel_name='hr.pila.payment', string='Pago PILA', readonly=True,
        copy=False, index=True)

    def _prepare_move_line_id(self):
        """ En los egresos de PILA cada débito conserva el tercero del pasivo
        (EPS, AFP, ARL, caja, ICBF, SENA) para que el saldo por entidad quede en cero """
        line_ids = super()._prepare_move_line_id()
        if not self.pila_payment_id:
            return line_ids
        AccountMoveLine = self.env['account.move.line']
        for command in line_ids:
            vals = command[2]
            if vals.get('voucher_line_id'):
                vals['partner_id'] = AccountMoveLine.browse(vals['voucher_line_id']).partner_id.id
        return line_ids

    def action_cancel(self):
        """ Anular el egreso de PILA anula el pago PILA """
        payments = self.filtered(
            lambda v: v.pila_payment_id and v.pila_payment_id.state == 'paid'
        ).pila_payment_id
        if self.env.context.get('pila_payment_cancel'):
            payments = payments.browse()
        for payment in payments:
            payment._check_cancel()
        res = super().action_cancel()
        for payment in payments:
            payment._do_cancel()
        return res
