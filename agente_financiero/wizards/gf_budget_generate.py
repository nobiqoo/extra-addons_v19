# -*- coding: utf-8 -*-
from datetime import date

from odoo import _, fields, models
from odoo.exceptions import UserError


class GfBudgetGenerate(models.TransientModel):
    _name = 'gf.budget.generate'
    _description = 'Generar presupuesto desde el año anterior'

    budget_id = fields.Many2one('gf.budget', required=True, ondelete='cascade')
    base_year = fields.Integer(string='Año base', required=True,
                               default=lambda self: fields.Date.context_today(self).year - 1)
    income_growth = fields.Float(string='Crecimiento de ingresos (%)', default=10.0)
    cost_growth = fields.Float(string='Crecimiento de costos (%)', default=8.0)
    expense_growth = fields.Float(string='Crecimiento de gastos (%)', default=6.0)
    replace = fields.Boolean(string='Reemplazar las líneas actuales', default=True)

    def action_generate(self):
        self.ensure_one()
        budget = self.budget_id
        engine = self.env['gf.engine']
        data = engine._load(budget.company_id)
        lines = []
        for rubro in data.rubros.values():
            if rubro.statement != 'pl':
                continue
            if rubro.group in ('ingreso_operacional', 'ingreso_no_operacional'):
                growth = self.income_growth
            elif rubro.group == 'costo':
                growth = self.cost_growth
            else:
                growth = self.expense_growth
            for month in range(1, 13):
                base = data.movement(date(self.base_year, month, 1), rubro.code)
                if abs(base) >= 1:
                    lines.append({'rubro_id': rubro.id, 'month': str(month), 'amount': round(base * (1 + growth / 100.0), 0)})
        if not lines:
            raise UserError(_("No hay movimiento contable en %s para tomar como base.", self.base_year))
        commands = [(5, 0, 0)] if self.replace else []
        budget.line_ids = commands + [(0, 0, line) for line in lines]
        return {'type': 'ir.actions.act_window', 'res_model': 'gf.budget', 'res_id': budget.id, 'view_mode': 'form'}
