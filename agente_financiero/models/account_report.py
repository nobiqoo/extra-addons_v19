# -*- coding: utf-8 -*-
"""Report engine on the management rubros of the Agente Financiero.

Report expressions use engine 'custom' with formula ``_report_custom_engine_gf_rubro`` and a subformula written
over the names below. Every name is the raw balance (debit − credit) of its accounts in the date scope:

* rubro codes: VENTAS, CARTERA, GASTO_PERSONAL... (homologation of the company, longest prefix wins)
* rubro groups: activo_corriente, pasivo_corriente, ingreso_operacional, costo, gasto_operacional...
* resultados: every income statement rubro (net income with opposite sign)

Plus period helpers: dias (days of the period), _anual (365 / dias), _inv_ventas (100 / net sales) and
_inv_activo (100 / total assets), to express a line as a percentage, e.g. ``GASTO_PERSONAL * _inv_ventas``.
Subformulas must be linear in the balances: the coefficient of each rubro decides which accounts a line
unfolds to and which journal items its audit shows.
"""
import logging
import re
from collections import defaultdict

from odoo import api, fields, models
from odoo.tools import SQL
from odoo.tools.safe_eval import safe_eval

from .gf_rubro import RUBRO_GROUPS

_logger = logging.getLogger(__name__)

GF_ENGINE = '_report_custom_engine_gf_rubro'
NAME_RE = re.compile(r'\b[A-Za-z_][A-Za-z0-9_]*\b')
PERIOD_NAMES = ('dias', '_anual', '_inv_ventas', '_inv_activo')
LEGACY_MODULE = 'agente_financiero_reports'
GF_REPORTS = ('gf_report_pl', 'gf_report_bs', 'gf_report_cf', 'gf_report_ebitda')


class AccountReport(models.Model):
    _inherit = 'account.report'

    # ── Merge of the former reports module ──────────────────────────────────

    @api.model
    def _gf_adopt_legacy_reports_module(self):
        """The reports lived in agente_financiero_reports, now merged here. Take over its records (reports, menus,
        actions) so that this update refreshes them instead of creating duplicates, and remove the module from the
        apps list: its code no longer exists, so it must not be offered for installation.
        Runs on every install and update of the module; does nothing once the merge is done."""
        cr = self.env.cr
        cr.execute("SELECT id FROM ir_module_module WHERE name = %s", [LEGACY_MODULE])
        legacy = cr.fetchone()
        if not legacy:
            return
        cr.execute("SELECT id FROM ir_module_module WHERE name = 'agente_financiero'")
        current = cr.fetchone()[0]
        cr.execute("""
            DELETE FROM ir_model_data legacy
                  USING ir_model_data current
                  WHERE legacy.module = %(legacy)s AND current.module = 'agente_financiero'
                    AND current.name = legacy.name
        """, {'legacy': LEGACY_MODULE})
        cr.execute("UPDATE ir_model_data SET module = 'agente_financiero' WHERE module = %s", [LEGACY_MODULE])
        adopted = cr.rowcount
        for table in ('ir_model_constraint', 'ir_model_relation'):
            cr.execute(SQL("UPDATE %s SET module = %s WHERE module = %s", SQL.identifier(table), current, legacy[0]))
        cr.execute("DELETE FROM ir_model_data WHERE model = 'ir.module.module' AND res_id = %s", [legacy[0]])
        cr.execute("DELETE FROM ir_module_module WHERE id = %s", [legacy[0]])
        self.env.registry.clear_cache()
        _logger.info('Agente Financiero: %s registros adoptados de %s; módulo retirado de la lista', adopted, LEGACY_MODULE)

    # ── Homologation ────────────────────────────────────────────────────────

    def _gf_companies(self, options):
        return self.env['res.company'].browse(self.get_report_company_ids(options))

    def _gf_account_map(self, options):
        """{account_id: (rubro code, group, statement)} for the companies of the report."""
        companies = self._gf_companies(options)
        cache_key = ('gf_account_map', tuple(companies.ids))
        cache = self.env.cr.cache
        if cache_key not in cache:
            Mapping = self.env['gf.rubro.mapping'].sudo()
            result = {}
            for company in companies:
                for account_id, rubro in Mapping._account_rubro_map(company).items():
                    if rubro and account_id not in result:
                        result[account_id] = (rubro.code, rubro.group, rubro.statement)
            cache[cache_key] = result
        return cache[cache_key]

    def _gf_excluded_journal_domain(self, options):
        journals = self._gf_companies(options).gf_excluded_journal_ids
        return [('journal_id', 'not in', journals.ids)] if journals else []

    def _gf_base_names(self, subformulas):
        names = {code: 0.0 for code in self.env['gf.rubro'].sudo().with_context(active_test=False).search([]).mapped('code')}
        names.update({group: 0.0 for group, _label in RUBRO_GROUPS})
        names['resultados'] = 0.0
        for subformula in subformulas:
            for name in NAME_RE.findall(subformula or ''):
                names.setdefault(name, 0.0)
        return names

    @staticmethod
    def _gf_names_of(info):
        code, group, statement = info
        return (code, group, 'resultados') if statement == 'pl' else (code, group)

    def _gf_coefficients(self, subformulas, account_map):
        """{(code, group, statement): coefficient} of the rubros that move at least one subformula."""
        base = self._gf_base_names(subformulas)
        base.update({name: 1.0 for name in PERIOD_NAMES})
        result = {}
        for info in set(account_map.values()):
            ones = dict(base, **{name: 1.0 for name in self._gf_names_of(info)})
            coefficient = 0.0
            for subformula in subformulas:
                coefficient += abs(safe_eval(subformula, dict(ones)) - safe_eval(subformula, dict(base)))
            if coefficient:
                result[info] = coefficient
        return result

    # ── Engine ──────────────────────────────────────────────────────────────

    def _report_custom_engine_gf_rubro(self, expressions, options, date_scope, current_groupby, next_groupby,
                                       offset=0, limit=None, warnings=None):
        report = self.env['account.report'].browse(options['report_id'])
        account_map = report._gf_account_map(options)
        subformulas = [expression.subformula for expression in expressions if expression.subformula]
        relevant = report._gf_coefficients(subformulas, account_map) if current_groupby else None

        rows = report._gf_balances(options, date_scope, current_groupby)
        base = report._gf_base_names(subformulas)
        totals = defaultdict(float)
        per_key = defaultdict(lambda: defaultdict(float))
        counts = defaultdict(int)
        for account_id, grouping_key, balance, aml_count in rows:
            info = account_map.get(account_id)
            if not info:
                continue
            names = self._gf_names_of(info)
            for name in names:
                totals[name] += balance
            if current_groupby and info in relevant:
                for name in names:
                    per_key[grouping_key][name] += balance
                counts[grouping_key] += aml_count
            elif not current_groupby:
                counts[None] += aml_count

        period = report._gf_period_values(options, date_scope, totals, subformulas)
        if not current_groupby:
            return dict(base, **totals, **period, has_sublines=bool(counts[None]))

        keys = sorted((key for key, count in counts.items() if count), key=self._gf_sort_key(current_groupby, counts))
        keys = keys[offset:offset + limit] if limit else keys[offset:]
        return [(key, dict(base, **per_key[key], **period, has_sublines=True)) for key in keys]

    def _gf_balances(self, options, date_scope, groupby=None):
        """[(account_id, grouping_key, balance, aml_count)] of the journal items of the report in the date scope."""
        AML = self.env['account.move.line']
        query = self._get_report_query(options, date_scope, domain=self._gf_excluded_journal_domain(options))
        groupby_sql = AML._field_to_sql('account_move_line', groupby, query) if groupby else SQL('NULL')
        return self.env.execute_query(SQL(
            """
            SELECT account_move_line.account_id,
                   %(groupby_sql)s AS grouping_key,
                   COALESCE(SUM(%(balance_select)s), 0.0) AS balance,
                   COUNT(account_move_line.id) AS aml_count
              FROM %(table_references)s
              %(currency_table_join)s
             WHERE %(search_condition)s
          GROUP BY account_move_line.account_id, grouping_key
            """,
            groupby_sql=groupby_sql,
            balance_select=self._currency_table_apply_rate(SQL('account_move_line.balance')),
            table_references=query.from_clause,
            currency_table_join=self._currency_table_aml_join(options),
            search_condition=query.where_clause,
        ))

    def _gf_group_totals(self, options, date_scope, totals=None):
        """Balance per rubro group; reuses the totals already computed when the scope is the same."""
        if totals is not None:
            return totals
        account_map = self._gf_account_map(options)
        result = defaultdict(float)
        for account_id, _key, balance, _count in self._gf_balances(options, date_scope):
            if account_id in account_map:
                result[account_map[account_id][1]] += balance
        return result

    def _gf_period_values(self, options, date_scope, totals, subformulas):
        """Period helpers. Percentages always divide by the sales of the period and the assets at its end,
        whatever the date scope of the line (e.g. the earnings of the fiscal year over total assets)."""
        used = {name for subformula in subformulas for name in NAME_RE.findall(subformula)}
        date_from = options['date'].get('date_from')
        date_to = options['date'].get('date_to')
        days = 1
        if date_from and date_to:
            days = max((fields.Date.to_date(date_to) - fields.Date.to_date(date_from)).days + 1, 1)
        sales = assets = 0.0
        if '_inv_ventas' in used:
            sales_totals = self._gf_group_totals(options, 'strict_range', totals if date_scope == 'strict_range' else None)
            sales = -sales_totals.get('ingreso_operacional', 0.0)
        if '_inv_activo' in used:
            asset_totals = self._gf_group_totals(options, 'from_beginning', totals if date_scope == 'from_beginning' else None)
            assets = asset_totals.get('activo_corriente', 0.0) + asset_totals.get('activo_no_corriente', 0.0)
        return {
            'dias': float(days),
            '_anual': 365.0 / days,
            '_inv_ventas': 100.0 / sales if sales else 0.0,
            '_inv_activo': 100.0 / assets if assets else 0.0,
        }

    def _gf_sort_key(self, groupby, counts):
        if groupby == 'account_id':
            accounts = self.env['account.account'].browse([key for key in counts if key])
            codes = {account.id: account.code or '' for account in accounts}
            return lambda key: (key is None, codes.get(key, ''))
        return lambda key: (key is None, str(key))

    # ── Display ─────────────────────────────────────────────────────────────

    def _build_column_dict(self, col_value, col_data, options=None, currency=False, digits=1, column_expression=None,
                           has_sublines=False, report_line_id=None):
        # Ratios in times (2,42 veces) need two decimals; Odoo shows one by default
        if options and column_expression and column_expression.figure_type == 'float' \
                and options.get('report_id') in self._gf_report_ids():
            digits = 2
        return super()._build_column_dict(col_value, col_data, options=options, currency=currency, digits=digits,
                                          column_expression=column_expression, has_sublines=has_sublines,
                                          report_line_id=report_line_id)

    def _gf_report_ids(self):
        IrModelData = self.env['ir.model.data']
        return {IrModelData._xmlid_to_res_id(f'agente_financiero.{xmlid}', raise_if_not_found=False)
                for xmlid in GF_REPORTS}

    # ── Audit ───────────────────────────────────────────────────────────────

    def _get_expression_audit_aml_domain(self, expression_to_audit, options):
        if expression_to_audit.engine == 'custom' and expression_to_audit.formula == GF_ENGINE:
            account_map = self._gf_account_map(options)
            relevant = self._gf_coefficients([expression_to_audit.subformula or ''], account_map)
            account_ids = [account_id for account_id, info in account_map.items() if info in relevant]
            if not account_ids:
                return None
            return [('account_id', 'in', account_ids)] + self._gf_excluded_journal_domain(options)
        return super()._get_expression_audit_aml_domain(expression_to_audit, options)
