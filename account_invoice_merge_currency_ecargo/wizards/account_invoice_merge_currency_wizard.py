# -*- coding: utf-8 -*-
from odoo import _, api, fields, models


class AccountInvoiceMergeCurrencyWizard(models.TransientModel):
    _name = 'account.invoice.merge.currency.wizard'
    _description = 'Select the target currency for a draft invoice merge'

    move_ids = fields.Many2many(
        comodel_name='account.move',
        string='Invoices to Merge',
        readonly=True,
    )
    currency_id = fields.Many2one(
        comodel_name='res.currency',
        string='Target Currency',
        required=True,
        help="Currency the merged invoice will be expressed in. It can be "
             "changed again later, while the merged invoice is still in "
             "draft state.",
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        if 'currency_id' in fields_list and not res.get('currency_id'):
            moves = self.env['account.move'].browse(
                self.env.context.get('default_move_ids'))
            if moves:
                res['currency_id'] = moves[0].currency_id.id
        return res

    def action_confirm(self):
        self.ensure_one()
        invoice = self.move_ids._merge_invoices_ecargo(self.currency_id)
        return {
            'type': 'ir.actions.act_window',
            'name': _('Merged Invoice (*%s)') % invoice.id,
            'res_model': 'account.move',
            'view_mode': 'form',
            'res_id': invoice.id,
            'target': 'current',
        }
