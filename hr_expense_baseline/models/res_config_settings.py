# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    advance_account_employee = fields.Many2one(
        related='company_id.advance_account_employee',
        readonly=False,
        comodel_name='account.account',
        string='Advance Account for Employee'
    )
    refund_expense_account = fields.Many2one(
        related='company_id.refund_expense_account',
        readonly=False,
        comodel_name='account.account',
        string='Refund Expense Account'
    )

    expense_ai_extract_mode = fields.Selection(
        related='company_id.expense_ai_extract_mode', readonly=False, required=True,
    )
    expense_ai_llm_model = fields.Selection(related='company_id.expense_ai_llm_model', readonly=False)
    expense_ai_instructions = fields.Text(related='company_id.expense_ai_instructions', readonly=False)

    @api.constrains('expense_ai_extract_mode', 'expense_ai_llm_model')
    def _check_expense_ai_model(self):
        for settings in self:
            if settings.expense_ai_extract_mode != 'off' and not settings.expense_ai_llm_model:
                raise ValidationError(_("Seleccione el modelo de IA para leer los soportes de gastos."))

    def set_values(self):
        super().set_values()
        # La lectura con IA reemplaza la digitalización por créditos IAP de Odoo: un soporte no se lee dos veces
        if self.expense_ai_extract_mode != 'off' \
                and self.company_id.expense_extract_show_ocr_option_selection != 'no_send':
            self.company_id.expense_extract_show_ocr_option_selection = 'no_send'
