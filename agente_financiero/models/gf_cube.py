# -*- coding: utf-8 -*-
"""
Monthly financial cube: posted movement by company × month × account × partner,
with the management rubro of the account. It is rebuilt every night, and
incrementally (only the months touched by entries changed since the last build)
whenever the dashboard or the agent needs it, so the figures match the
accounting reports of Odoo.
"""
import logging
from datetime import timedelta

from odoo import api, fields, models

from .gf_tools import month_start

_logger = logging.getLogger(__name__)


class GfCubeLine(models.Model):
    _name = 'gf.cube.line'
    _description = 'Cubo financiero mensual'
    _order = 'date desc, id'

    company_id = fields.Many2one('res.company', string='Compañía', required=True, index=True)
    date = fields.Date(string='Mes', required=True, index=True)
    account_id = fields.Many2one('account.account', string='Cuenta', required=True, index=True, ondelete='cascade')
    rubro_id = fields.Many2one('gf.rubro', string='Rubro', index=True, ondelete='set null')
    partner_id = fields.Many2one('res.partner', string='Tercero', index=True, ondelete='set null')
    debit = fields.Float(string='Débito')
    credit = fields.Float(string='Crédito')
    balance = fields.Float(string='Movimiento (débito − crédito)')
    line_count = fields.Integer(string='Apuntes')

    @api.model
    def _base_domain(self, company):
        # Section and note lines of invoices have no account and no amounts
        domain = [('company_id', '=', company.id), ('parent_state', '=', 'posted'), ('account_id', '!=', False)]
        if company.gf_excluded_journal_ids:
            domain.append(('journal_id', 'not in', company.gf_excluded_journal_ids.ids))
        return domain

    @api.model
    def _rebuild(self, companies=None, full=False):
        """Rebuild the cube. Incremental by default: only from the first month touched by
        journal entries modified since the last build."""
        companies = companies or self.env['res.company'].search([])
        Move = self.env['account.move'].sudo()
        for company in companies:
            now = fields.Datetime.now()
            date_from = None
            if not full and company.gf_cube_last_build:
                changed = Move.search([('company_id', '=', company.id),
                                       ('write_date', '>=', company.gf_cube_last_build - timedelta(minutes=5))],
                                      order='date asc', limit=1)
                if not changed:
                    company.sudo().gf_cube_last_build = now
                    continue
                date_from = month_start(changed.date)
            self._rebuild_company(company, date_from)
            company.sudo().gf_cube_last_build = now

    @api.model
    def _rebuild_company(self, company, date_from=None):
        Cube = self.sudo()
        domain = self._base_domain(company)
        old = [('company_id', '=', company.id)]
        if date_from:
            domain.append(('date', '>=', date_from))
            old.append(('date', '>=', date_from))
        Cube.search(old).unlink()
        groups = self.env['account.move.line'].sudo()._read_group(
            domain, groupby=['account_id', 'partner_id', 'date:month'],
            aggregates=['debit:sum', 'credit:sum', 'balance:sum', '__count'])
        rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
        vals = []
        for account, partner, month, debit, credit, balance, count in groups:
            rubro = rubro_map.get(account.id)
            vals.append({
                'company_id': company.id,
                'date': month,
                'account_id': account.id,
                'rubro_id': rubro.id if rubro else False,
                'partner_id': partner.id or False,
                'debit': debit,
                'credit': credit,
                'balance': balance,
                'line_count': count,
            })
        for start in range(0, len(vals), 5000):
            Cube.create(vals[start:start + 5000])
        _logger.info("Agente financiero: cubo de %s recalculado desde %s (%s filas)",
                     company.name, date_from or 'el inicio', len(vals))

    @api.model
    def _remap_rubros(self, companies):
        """After a homologation change, update the rubro of the cube lines without rebuilding."""
        for company in companies:
            rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
            by_rubro = {}
            for account_id, rubro in rubro_map.items():
                by_rubro.setdefault(rubro.id if rubro else False, []).append(account_id)
            Cube = self.sudo()
            for rubro_id, account_ids in by_rubro.items():
                Cube.search([('company_id', '=', company.id), ('account_id', 'in', account_ids),
                             ('rubro_id', '!=', rubro_id)]).write({'rubro_id': rubro_id})

    @api.model
    def _ensure_fresh(self, company):
        self._rebuild(company)

    @api.model
    def _cron_rebuild(self):
        self._rebuild(full=True)
