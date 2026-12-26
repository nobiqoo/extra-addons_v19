# -*- coding: utf-8 -*-

from odoo import fields, models


class HrExpenseSheetRefuseWizard(models.TransientModel):
    """Rechazo del reporte de gastos con motivo: el reporte vuelve a borrador."""
    _name = 'hr.expense.sheet.refuse.wizard'
    _description = 'Motivo de rechazo del reporte de gastos'

    reason = fields.Char(string='Motivo', required=True)
    sheet_ids = fields.Many2many(comodel_name='hr.expense.sheet', string='Reportes')

    def action_refuse(self):
        self.ensure_one()
        self.sheet_ids._do_refuse(self.reason)
        return {'type': 'ir.actions.act_window_close'}
