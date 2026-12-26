# -*- coding: utf-8 -*-
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .gf_tools import MONTHS_ES_LONG

MONTH_SELECTION = [(str(i + 1), name.capitalize()) for i, name in enumerate(MONTHS_ES_LONG)]


class GfBudget(models.Model):
    _name = 'gf.budget'
    _description = 'Presupuesto de gestión'
    _inherit = ['mail.thread']
    _order = 'year desc, id desc'

    name = fields.Char(string='Nombre', required=True, tracking=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    year = fields.Integer(string='Año', required=True, default=lambda self: fields.Date.today().year, tracking=True)
    state = fields.Selection([('draft', 'Borrador'), ('active', 'Vigente'), ('closed', 'Cerrado')],
                             string='Estado', default='draft', required=True, tracking=True,
                             help='Solo el presupuesto vigente se compara en el tablero y en las alertas.')
    line_ids = fields.One2many('gf.budget.line', 'budget_id', string='Líneas', copy=True)
    total_income = fields.Monetary(string='Ingresos', compute='_compute_totals')
    total_expense = fields.Monetary(string='Costos y gastos', compute='_compute_totals')
    note = fields.Html(string='Notas')

    @api.depends('line_ids.amount', 'line_ids.rubro_id')
    def _compute_totals(self):
        for budget in self:
            income = expense = 0.0
            for line in budget.line_ids:
                if line.rubro_id.group in ('ingreso_operacional', 'ingreso_no_operacional'):
                    income += line.amount * (1 if line.rubro_id.nature == 'credit' else -1)
                elif line.rubro_id.statement == 'pl':
                    expense += line.amount
            budget.total_income = income
            budget.total_expense = expense

    @api.constrains('state', 'year', 'company_id')
    def _check_single_active(self):
        for budget in self.filtered(lambda b: b.state == 'active'):
            if self.search_count([('id', '!=', budget.id), ('state', '=', 'active'),
                                  ('year', '=', budget.year), ('company_id', '=', budget.company_id.id)]):
                raise ValidationError(_("Ya hay un presupuesto vigente de %s para esta compañía.", budget.year))

    def action_activate(self):
        self.state = 'active'

    def action_close(self):
        self.state = 'closed'

    def action_draft(self):
        self.state = 'draft'

    def action_open_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Líneas de %s', self.name),
            'res_model': 'gf.budget.line',
            'view_mode': 'pivot,list',
            'domain': [('budget_id', '=', self.id)],
            'context': {'default_budget_id': self.id},
        }

    @api.model
    def _budget_amounts(self, company, months):
        """{month_start: {rubro_code: amount}} of the active budgets."""
        years = {m.year for m in months}
        lines = self.env['gf.budget.line'].search([
            ('budget_id.company_id', '=', company.id), ('budget_id.state', '=', 'active'),
            ('budget_id.year', 'in', list(years))])
        result = {}
        for line in lines:
            month = date(line.budget_id.year, int(line.month), 1)
            result.setdefault(month, {}).setdefault(line.rubro_id.code, 0.0)
            result[month][line.rubro_id.code] += line.amount
        return result


class GfBudgetLine(models.Model):
    _name = 'gf.budget.line'
    _description = 'Línea del presupuesto de gestión'
    _order = 'budget_id, rubro_id, month'

    budget_id = fields.Many2one('gf.budget', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='budget_id.company_id', store=True)
    currency_id = fields.Many2one(related='budget_id.currency_id')
    rubro_id = fields.Many2one('gf.rubro', string='Rubro', required=True, domain=[('statement', '=', 'pl')])
    month = fields.Selection(MONTH_SELECTION, string='Mes', required=True)
    amount = fields.Monetary(string='Valor', help='En la naturaleza del rubro: ingresos y gastos en positivo.')

    _uniq = models.Constraint('unique(budget_id, rubro_id, month)', 'El rubro ya tiene valor en ese mes.')
