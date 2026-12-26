# -*- coding: utf-8 -*-
"""Drill-down links: a figure of an answer opens the journal items behind it (/odoo/gf.drill/<id>)."""
from odoo import api, fields, models
from odoo.tools.safe_eval import datetime as safe_datetime, safe_eval


class GfDrill(models.Model):
    _name = 'gf.drill'
    _description = 'Detalle contable de una cifra'
    _order = 'id desc'

    name = fields.Char(string='Cifra', required=True)
    company_id = fields.Many2one('res.company', string='Compañía', required=True)
    date_from = fields.Date(string='Desde')
    date_to = fields.Date(string='Hasta')
    domain = fields.Text(string='Filtro', required=True)
    user_id = fields.Many2one('res.users', string='Usuario', default=lambda self: self.env.user)
    line_ids = fields.Many2many('account.move.line', string='Apuntes', compute='_compute_lines')
    line_count = fields.Integer(string='Número de apuntes', compute='_compute_lines')
    total = fields.Float(string='Saldo (débito − crédito)', compute='_compute_lines')

    def _domain(self):
        self.ensure_one()
        # Domains are stored with repr() of their dates: datetime.date(2026, 11, 1)
        return safe_eval(self.domain, {'datetime': safe_datetime})

    def _compute_lines(self):
        AML = self.env['account.move.line']
        for drill in self:
            domain = drill._domain()
            drill.line_ids = AML.search(domain, limit=200, order='date desc, id desc')
            drill.line_count = AML.search_count(domain)
            [(total,)] = AML._read_group(domain, aggregates=['balance:sum'])
            drill.total = total or 0.0

    def _url(self):
        self.ensure_one()
        return f'/odoo/gf.drill/{self.id}'

    def action_open_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.name,
            'res_model': 'account.move.line',
            'view_mode': 'list,pivot,form',
            'views': [(self.env.ref('account.view_move_line_tree').id, 'list'), (False, 'pivot'), (False, 'form')],
            'domain': self._domain(),
            'context': {'search_default_group_by_account': 1, 'create': False},
        }

    @api.autovacuum
    def _gc_old(self):
        self.search([('create_date', '<', fields.Datetime.subtract(fields.Datetime.now(), days=90))]).unlink()
