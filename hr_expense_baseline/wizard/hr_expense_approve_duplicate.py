# -*- coding: utf-8 -*-

from odoo import fields, models, _


class HrExpenseApproveDuplicate(models.TransientModel):
    """Cuando la aprobación viene del reporte de gastos, el asistente de duplicados de v19
    actúa solo sobre el reporte (y sus líneas), no sobre otros gastos duplicados."""
    _inherit = 'hr.expense.approve.duplicate'

    sheet_ids = fields.Many2many(comodel_name='hr.expense.sheet', string='Reportes')

    def action_approve(self):
        if self.sheet_ids:
            self.sheet_ids._do_approve_sheet()
            return {'type': 'ir.actions.act_window_close'}
        return super().action_approve()

    def action_refuse(self):
        if self.sheet_ids:
            self.sheet_ids._do_refuse(_("Gasto duplicado"))
            return {'type': 'ir.actions.act_window_close'}
        return super().action_refuse()
