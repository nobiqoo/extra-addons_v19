# -*- coding: utf-8 -*-
from odoo import api, fields, models, tools
from odoo.tools import SQL

# budget.analytic.state (v19) -> crossovered.budget.state (v16)
STATE_V16 = {'draft': 'draft', 'confirmed': 'confirm', 'revised': 'validate', 'done': 'done', 'canceled': 'cancel'}


class CrossoveredBudgetLines(models.Model):
    """v16 name and fields of the budget lines, read-only, over budget.line (same ids)."""
    _name = 'crossovered.budget.lines'
    _description = 'Budget Line (v16 compatibility)'
    _auto = False
    _order = 'date_from, id'

    crossovered_budget_id = fields.Many2one('budget.analytic', string='Budget', readonly=True)
    date_from = fields.Date(readonly=True)
    date_to = fields.Date(readonly=True)
    planned_amount = fields.Monetary(readonly=True, currency_field='currency_id')
    company_id = fields.Many2one('res.company', readonly=True)
    budget_state = fields.Char(readonly=True)  # v19 state, raw
    crossovered_budget_state = fields.Selection(
        [('draft', 'Draft'), ('cancel', 'Cancelled'), ('confirm', 'Confirmed'),
         ('validate', 'Validated'), ('done', 'Done')],
        compute='_compute_legacy', search='_search_crossovered_budget_state')
    paid_date = fields.Date(compute='_compute_legacy')
    general_budget_id = fields.Char(compute='_compute_legacy', help='Budgetary positions no longer exist in v19: always False')
    analytic_account_id = fields.Many2one(
        'account.analytic.account', compute='_compute_legacy', search='_search_analytic_account_id')
    analytic_plan_id = fields.Many2one('account.analytic.plan', compute='_compute_legacy')
    name = fields.Char(compute='_compute_legacy')
    currency_id = fields.Many2one('res.currency', compute='_compute_legacy')
    practical_amount = fields.Monetary(compute='_compute_legacy', currency_field='currency_id')
    theoritical_amount = fields.Monetary(compute='_compute_legacy', currency_field='currency_id')
    percentage = fields.Float(compute='_compute_legacy')
    is_above_budget = fields.Boolean(compute='_compute_legacy')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT bl.id, bl.budget_analytic_id AS crossovered_budget_id, bl.date_from, bl.date_to,
                       bl.budget_amount AS planned_amount, bl.company_id,
                       bl.budget_analytic_state AS budget_state
                  FROM budget_line bl
            )""")

    @api.model
    def _plan_fnames(self):
        return [fname for fname in self.env['budget.line']._fields
                if fname == 'account_id' or (fname.startswith('x_plan') and fname.endswith('_id'))]

    def _practical_amounts_v16(self, accounts):
        """Valor real como en v16: suma de las líneas analíticas de la cuenta en el periodo, de
        cualquier cuenta contable (v19 budget.report excluye los pasivos y daría otro número)."""
        aal_fnames = [f for f in self.env['account.analytic.line']._fields
                      if f == 'account_id' or (f.startswith('x_plan') and f.endswith('_id'))]
        result = {}
        for rec in self:
            account = accounts[rec.id]
            if not account:
                result[rec.id] = 0.0
                continue
            cond = SQL(' OR ').join(SQL('%s = %s', SQL.identifier(f), account.id) for f in aal_fnames)
            self.env.cr.execute(SQL(
                'SELECT COALESCE(SUM(amount), 0) FROM account_analytic_line WHERE (%s) AND date BETWEEN %s AND %s',
                cond, rec.date_from, rec.date_to))
            result[rec.id] = self.env.cr.fetchone()[0]
        return result

    @api.depends_context('uid')
    def _compute_legacy(self):
        fnames = self._plan_fnames()
        lines = self.env['budget.line'].browse(self.ids)
        accounts = {rec.id: next((bl[f] for f in fnames if bl[f]), self.env['account.analytic.account'])
                    for rec, bl in zip(self, lines)}
        practical = self._practical_amounts_v16(accounts)
        for rec, bl in zip(self, lines):
            # v16 tenía una sola cuenta analítica por línea: la primera de las columnas de planes
            account = accounts[rec.id]
            rec.analytic_account_id = account
            rec.analytic_plan_id = account.plan_id
            rec.name = bl.budget_analytic_id.name
            rec.currency_id = bl.currency_id
            rec.practical_amount = practical[rec.id]
            rec.theoritical_amount = bl.theoritical_amount
            rec.percentage = rec.theoritical_amount and rec.practical_amount / rec.theoritical_amount or 0.0
            rec.is_above_budget = rec.practical_amount > rec.planned_amount
            rec.crossovered_budget_state = STATE_V16.get(rec.budget_state, rec.budget_state)
            rec.paid_date = False
            rec.general_budget_id = False

    def _search_analytic_account_id(self, operator, value):
        domain = ['|'] * (len(self._plan_fnames()) - 1)
        for fname in self._plan_fnames():
            domain.append((fname, operator, value))
        return [('id', 'in', self.env['budget.line']._search(domain))]

    def _search_crossovered_budget_state(self, operator, value):
        inverse = {v: k for k, v in STATE_V16.items()}
        if isinstance(value, str):
            value = inverse.get(value, value)
        elif value and not isinstance(value, bool):  # v19 normaliza a 'in' con un OrderedSet
            value = [inverse.get(v, v) for v in value]
        return [('budget_state', operator, value)]
