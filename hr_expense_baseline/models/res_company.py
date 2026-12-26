# -*- coding: utf-8 -*-

from odoo import api, fields, models

EXPENSE_AI_EXTRACT_MODES = [
    ('off', 'Desactivada'),
    ('manual', 'Manual (botón "Leer con IA")'),
    ('auto', 'Automática al adjuntar el soporte'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    advance_account_employee = fields.Many2one(
        'account.account', string='Advance Account for Employee'
    )
    refund_expense_account = fields.Many2one(
        'account.account', string='Refund Expense Account'
    )
    expenses_journal_id = fields.Many2one(
        'account.journal', string='Diario cruce de gastos'
    )

    # === Lectura de soportes con IA === #
    @api.model
    def _get_expense_ai_model_selection(self):
        # Modelos de todos los proveedores del módulo IA: OpenAI, Gemini y los que agreguen otros
        # módulos (p. ej. Claude con ai_anthropic)
        return self.env['ai.agent']._get_llm_model_selection()

    expense_ai_extract_mode = fields.Selection(
        selection=EXPENSE_AI_EXTRACT_MODES,
        string='Lectura de soportes con IA',
        default='off',
        required=True,
    )
    expense_ai_llm_model = fields.Selection(
        selection=_get_expense_ai_model_selection,
        string='Modelo de IA para soportes',
    )
    expense_ai_instructions = fields.Text(
        string='Instrucciones adicionales para la IA',
        help='Indicaciones propias de la compañía para leer los soportes, por ejemplo cómo nombrar los gastos.',
    )
