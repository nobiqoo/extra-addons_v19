# -*- coding: utf-8 -*-
# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import models, fields, api, _


class AccountMove(models.Model):
    _inherit = 'account.move'

    expense_id = fields.Many2one('hr.expense', string='Expense')
    expense_sheet_id = fields.Many2one(
        comodel_name='hr.expense.sheet',
        string='Reporte de gastos',
        compute='_compute_expense_sheet_id',
        store=True,
        index='btree_not_null',
        readonly=True,
        copy=False,
    )

    @api.depends('expense_ids.sheet_id', 'expense_id.sheet_id')
    def _compute_expense_sheet_id(self):
        for move in self:
            move.expense_sheet_id = (move.expense_ids.sheet_id or move.expense_id.sheet_id)[:1]

    def action_open_expense_sheet(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.expense.sheet',
            'view_mode': 'form',
            'views': [(False, 'form')],
            'res_id': self.expense_sheet_id.id,
        }

    @api.model_create_multi
    def create(self, vals_list):
        moves = super().create(vals_list)
        # l10n_co_bloodo: las facturas de gastos en diarios de FE se envían después (documento soporte)
        if 'fe_send_later' in self._fields:
            moves.filtered(
                lambda m: m.expense_id and m.journal_id.is_einvoicing and not m.fe_send_later
            ).fe_send_later = True
        return moves

    def _is_employee_expense_bill(self):
        """Factura generada desde un gasto pagado por el empleado (la por pagar va al empleado).
        Las facturas de gastos pagados por la empresa con tarjeta usan la por pagar del asociado."""
        self.ensure_one()
        return bool(self.expense_id) and self.expense_id.payment_mode != 'company_account'

    def _prepare_product_base_line_for_taxes_computation(self, product_line):
        # En gastos los impuestos siempre son incluidos: la factura de proveedor del gasto pagado
        # por la empresa debe totalizar exactamente el total del gasto (el estándar solo lo hace
        # para los gastos del empleado).
        results = super()._prepare_product_base_line_for_taxes_computation(product_line)
        if product_line.expense_id.payment_mode == 'company_account' and product_line.move_id.is_purchase_document():
            results['special_mode'] = 'total_included'
        return results

    def _get_voucher_partner(self):
        res = super(AccountMove, self)._get_voucher_partner()
        if self.expense_id:
            res = self.expense_id.employee_id._get_expense_partner()
        return res

    # def _post(self, soft=True):
    #     partner_ids = {}
    #     for move in self:
    #         partner_ids[move.id] = {
    #             line.id: line.partner_id.id for line in move.line_ids
    #         }

    #     res = super(AccountMove, self)._post(soft)

    #     for move in self:
    #         for line in move.line_ids:
    #             if move.id in partner_ids and line.id in partner_ids[move.id]:
    #                 line.partner_id = partner_ids[move.id][line.id]

    #     return res
