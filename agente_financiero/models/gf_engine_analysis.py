# -*- coding: utf-8 -*-
"""Analysis tools of the engine: statements, variances with drill-down, diagnosis models and dynamic queries."""
import math
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.safe_eval import safe_eval

from .gf_engine import PL_COMPOSITION, VARIABLE_LABELS
from .gf_tools import (ZONE_SCORE, add_months, compute_zone, div, fmt_money, fmt_number, fmt_value, is_number,
                       month_end, month_label, month_label_long, month_range, month_start, parse_period,
                       round_or_none)

MORE_IS_BETTER_VARS = {'ventas', 'utilidad_bruta', 'utilidad_operacional', 'ebitda', 'utilidad_antes_impuestos',
                       'utilidad_neta', 'ingresos_no_operacionales', 'ingresos_fin'}
GROUP_BY_OPTIONS = ('mes', 'rubro', 'cuenta', 'tercero', 'producto', 'analitica')


class GfEngineAnalysis(models.AbstractModel):
    _inherit = 'gf.engine'

    # ── Statements ──────────────────────────────────────────────────────────

    @api.model
    def _waterfall(self, data, month_a, month_b):
        """How net income goes from month_a to month_b, by line of the income statement."""
        va = data.pl_month(month_a)
        vb = data.pl_month(month_b)
        steps = [
            (_("Ventas"), vb['ventas'] - va['ventas'], 'ventas'),
            (_("Costo de ventas"), -(vb['costo_ventas'] - va['costo_ventas']), 'costo_ventas'),
            (_("Gastos de personal"), -(vb['gastos_personal'] - va['gastos_personal']), 'gastos_personal'),
            (_("Gastos de administración"), -(vb['gastos_admin'] - va['gastos_admin']), 'gastos_admin'),
            (_("Gastos de ventas"), -(vb['gastos_ventas'] - va['gastos_ventas']), 'gastos_ventas'),
            (_("Depreciaciones"), -(vb['depreciacion'] - va['depreciacion']), 'depreciacion'),
        ]
        other_op = (vb['gastos_operacionales'] - vb['gastos_personal'] - vb['gastos_admin'] - vb['gastos_ventas']
                    - vb['depreciacion']) - (va['gastos_operacionales'] - va['gastos_personal'] - va['gastos_admin']
                                             - va['gastos_ventas'] - va['depreciacion'])
        if abs(other_op) > 0.5:
            steps.append((_("Otros gastos operacionales"), -other_op, 'gastos_operacionales'))
        steps += [
            (_("No operacionales"), (vb['ingresos_no_operacionales'] - vb['gastos_no_operacionales'])
             - (va['ingresos_no_operacionales'] - va['gastos_no_operacionales']), 'gastos_no_operacionales'),
            (_("Impuesto de renta"), -(vb['impuesto_renta'] - va['impuesto_renta']), 'IMPUESTO_RENTA'),
        ]
        return {
            'from_label': month_label(month_a), 'to_label': month_label(month_b),
            'start': round(va['utilidad_neta'], 2), 'end': round(vb['utilidad_neta'], 2),
            'steps': [{'name': name, 'value': round(value, 2), 'concept': concept} for name, value, concept in steps],
        }

    @api.model
    def _pl_table(self, data, month, budget_data=None):
        company = data.company
        symbol = company.currency_id.symbol or '$'
        v = self._variables(data, month)
        prev = self._variables(data, add_months(month, -1))
        ly = self._variables(data, add_months(month, -12))
        bud = self._variables(budget_data, month) if budget_data is not None and month in budget_data.overrides else None
        rows_def = [
            ('ventas', _("Ventas netas"), 'normal'), ('costo_ventas', _("Costo de ventas"), 'normal'),
            ('utilidad_bruta', _("Utilidad bruta"), 'subtotal'), ('gastos_personal', _("Gastos de personal"), 'normal'),
            ('gastos_admin', _("Gastos de administración"), 'normal'), ('gastos_ventas', _("Gastos de ventas"), 'normal'),
            ('depreciacion', _("Depreciaciones y amortizaciones"), 'normal'),
            ('utilidad_operacional', _("Utilidad operacional"), 'subtotal'), ('ebitda', _("EBITDA"), 'highlight'),
            ('ingresos_no_operacionales', _("Ingresos no operacionales"), 'normal'),
            ('gastos_no_operacionales', _("Gastos no operacionales"), 'normal'),
            ('utilidad_antes_impuestos', _("Utilidad antes de impuestos"), 'subtotal'),
            ('impuesto_renta', _("Impuesto de renta"), 'normal'), ('utilidad_neta', _("Utilidad neta"), 'total'),
        ]
        columns = [month_label(month), month_label(add_months(month, -1)), month_label(add_months(month, -12)),
                   _("Presupuesto"), _("Acumulado año"), _("Acum. año anterior")]
        rows = []
        for key, name, style in rows_def:
            values = [v[key], prev[key], ly[key], bud[key] if bud else None, v[f'{key}_ytd'], ly[f'{key}_ytd']]
            rows.append({'key': key, 'name': name, 'style': style, 'values': [round_or_none(x) for x in values],
                         'fmt': [fmt_money(x, symbol, short=True) for x in values]})
        margin = [div(v['utilidad_bruta'], v['ventas']), div(prev['utilidad_bruta'], prev['ventas']),
                  div(ly['utilidad_bruta'], ly['ventas']),
                  div(bud['utilidad_bruta'], bud['ventas']) if bud else None,
                  div(v['utilidad_bruta_ytd'], v['ventas_ytd']), div(ly['utilidad_bruta_ytd'], ly['ventas_ytd'])]
        rows.insert(3, {'key': 'margen_bruto', 'name': _("Margen bruto"), 'style': 'pct',
                        'values': [round_or_none(m * 100 if m is not None else None) for m in margin],
                        'fmt': [fmt_value(m * 100 if m is not None else None, 'pct') for m in margin]})
        return {'columns': columns, 'rows': rows}

    @api.model
    def _balance_sheet(self, data, month):
        company = data.company
        symbol = company.currency_id.symbol or '$'
        bal = data.balance(month)
        v = self._variables(data, month)
        groups = defaultdict(list)
        for code, value in bal.items():
            rubro = data.rubros[code]
            if abs(value) > 0.5:
                groups[rubro.group].append({'rubro': rubro.name, 'code': code, 'value': round(value, 2),
                                            'fmt': fmt_money(value, symbol)})
        if abs(v['utilidad_neta_ytd']) > 0.5 or abs(v['utilidades_retenidas']) > 0.5:
            groups['patrimonio'].append({'rubro': _("Resultados no cerrados (ejercicio y anteriores)"),
                                         'code': 'PL', 'value': round(data.pl_cumulative(month), 2),
                                         'fmt': fmt_money(data.pl_cumulative(month), symbol)})
        totals = {k: v[k] for k in ('activo_corriente', 'activo_no_corriente', 'activo_total', 'pasivo_corriente',
                                    'pasivo_no_corriente', 'pasivo_total', 'patrimonio')}
        return {'fecha': fields.Date.to_string(month_end(month)), 'grupos': dict(groups),
                'totales': {k: round(x, 2) for k, x in totals.items()},
                'totales_fmt': {k: fmt_money(x, symbol) for k, x in totals.items()},
                'cuadra': abs(v['activo_total'] - v['pasivo_total'] - v['patrimonio']) < 1}

    # ── Diagnosis models ────────────────────────────────────────────────────

    @api.model
    def _dupont(self, data, month):
        def factors(m):
            v = self._variables(data, m)
            return {
                'margen_neto': div(v['utilidad_neta_12m'], v['ventas_12m']),
                'rotacion_activos': div(v['ventas_12m'], v['activo_total']),
                'apalancamiento': div(v['activo_total'], v['patrimonio']),
                'carga_tributaria': div(v['utilidad_neta_12m'], v['utilidad_antes_impuestos_12m']),
                'carga_financiera': div(v['utilidad_antes_impuestos_12m'], v['utilidad_operacional_12m']),
                'margen_operacional': div(v['utilidad_operacional_12m'], v['ventas_12m']),
                'roe': div(v['utilidad_neta_12m'], v['patrimonio']),
                'roa': div(v['utilidad_neta_12m'], v['activo_total']),
            }
        now, ly = factors(month), factors(add_months(month, -12))
        labels = {
            'margen_neto': _("Margen neto"), 'rotacion_activos': _("Rotación de activos"),
            'apalancamiento': _("Apalancamiento"), 'carga_tributaria': _("Carga tributaria"),
            'carga_financiera': _("Carga financiera"), 'margen_operacional': _("Margen operacional"),
        }
        pct = {'margen_neto', 'margen_operacional'}

        def item(key):
            scale = 100 if key in pct else 1
            return {'key': key, 'name': labels[key],
                    'value': round_or_none(now[key] * scale if now[key] is not None else None, 3),
                    'ly': round_or_none(ly[key] * scale if ly[key] is not None else None, 3),
                    'unit': 'pct' if key in pct else 'ratio'}
        factors3 = [item(k) for k in ('margen_neto', 'rotacion_activos', 'apalancamiento')]
        factors5 = [item(k) for k in ('carga_tributaria', 'carga_financiera', 'margen_operacional',
                                      'rotacion_activos', 'apalancamiento')]
        explanation = ''
        driver = None
        if now['roe'] is not None and ly['roe'] is not None:
            contributions = {}
            for key in ('margen_neto', 'rotacion_activos', 'apalancamiento'):
                if now[key] and ly[key] and now[key] > 0 and ly[key] > 0:
                    contributions[key] = math.log(now[key] / ly[key])
            if contributions:
                change = now['roe'] - ly['roe']
                same_sign = {k: c for k, c in contributions.items() if (c > 0) == (change > 0)} or contributions
                driver = max(same_sign, key=lambda k: abs(same_sign[k]))
                direction = _("subió") if change > 0 else _("bajó")
                explanation = _("El ROE %(dir)s de %(a)s %% a %(b)s %%. El factor que más lo explica es %(f)s.",
                                dir=direction, a=fmt_number(ly['roe'] * 100, 1), b=fmt_number(now['roe'] * 100, 1),
                                f=labels[driver].lower())
                if driver == 'apalancamiento' and change > 0:
                    explanation += ' ' + _("Subió porque aumentó la deuda, no porque el negocio sea más rentable.")
                elif driver == 'margen_neto':
                    explanation += ' ' + _("Viene de vender con mejor o peor margen.")
                elif driver == 'rotacion_activos':
                    explanation += ' ' + _("Viene de usar mejor o peor los activos para vender.")
        return {
            'roe': round_or_none(now['roe'] * 100 if now['roe'] is not None else None, 2),
            'roe_ly': round_or_none(ly['roe'] * 100 if ly['roe'] is not None else None, 2),
            'roa': round_or_none(now['roa'] * 100 if now['roa'] is not None else None, 2),
            'factors3': factors3, 'factors5': factors5, 'driver': driver, 'explanation': explanation,
            'basis': _("Últimos 12 meses a %s", month_label_long(month)),
        }

    @api.model
    def _zscore_history(self, data, month, history=24):
        company = data.company
        labels, values = [], []
        for m in month_range(add_months(month, -(history - 1)), month):
            labels.append(month_label(m))
            values.append(round_or_none(self._z_score(company, self._variables(data, m))['value'], 3))
        current = self._z_score(company, self._variables(data, month))
        version = dict(company._fields['gf_z_version']._description_selection(self.env)).get(company.gf_z_version)
        return {
            'version': version, 'value': round_or_none(current['value'], 3), 'zone': current['zone'],
            'low': current['low'], 'high': current['high'],
            'x': [round_or_none(x, 4) for x in current['x']],
            'series': {'labels': labels, 'values': values},
            'note': _("Es una señal de alerta, no un veredicto: el modelo se calibró con empresas de otros mercados."),
        }

    @api.model
    def _eva_history(self, data, month, history=24):
        labels, eva, uodi, charge = [], [], [], []
        for m in month_range(add_months(month, -(history - 1)), month):
            v = self._variables(data, m)
            monthly_uodi = v['utilidad_operacional'] * (1 - v['tasa_renta'] / 100.0)
            monthly_charge = v['wacc'] / 100.0 / 12.0 * v['capital_invertido']
            labels.append(month_label(m))
            uodi.append(round(monthly_uodi, 2))
            charge.append(round(monthly_charge, 2))
            eva.append(round(monthly_uodi - monthly_charge, 2))
        v = self._variables(data, month)
        symbol = data.company.currency_id.symbol or '$'
        return {
            'eva_12m': round(v['eva_12m'], 2), 'eva_12m_fmt': fmt_money(v['eva_12m'], symbol, short=True),
            'wacc': round(v['wacc'], 2), 'ke': round(v['ke'], 2), 'kd': round(v['kd'], 2),
            'uodi_12m': round(v['uodi_12m'], 2), 'capital_invertido': round(v['capital_invertido'], 2),
            'capital_invertido_fmt': fmt_money(v['capital_invertido'], symbol, short=True),
            'series': {'labels': labels, 'eva': eva, 'uodi': uodi, 'capital_charge': charge},
            'by_analytic': self._eva_by_analytic(data, month),
        }

    @api.model
    def _eva_by_analytic(self, data, month):
        """EVA by analytic account (line of business) for the last 12 months. The capital is
        allocated by share of sales, so it is an approximation."""
        if not self.env['account.analytic.plan'].has_access('read'):
            return []  # without analytic accounting the rest of the dashboard must still load
        company = data.company
        date_from, date_to = add_months(month, -11), month_end(month)
        rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
        groups = self._analytic_groups(
            company, [('company_id', '=', company.id), ('date', '>=', date_from), ('date', '<=', date_to),
                      ('general_account_id', '!=', False)], ['general_account_id'])
        per = defaultdict(lambda: {'ventas': 0.0, 'uo': 0.0, 'costos': 0.0})
        for analytic, account, amount in groups:
            rubro = rubro_map.get(account.id)
            if not rubro or rubro.group not in ('ingreso_operacional', 'costo', 'gasto_operacional'):
                continue
            per[analytic]['uo'] += amount
            if rubro.group == 'ingreso_operacional':
                per[analytic]['ventas'] += amount
            else:
                per[analytic]['costos'] += amount
        # Without costs and expenses distributed by analytic, the EVA by line would only reflect sales
        if not per or not any(p['costos'] for p in per.values()):
            return []
        v = self._variables(data, month)
        total_sales = sum(p['ventas'] for p in per.values()) or 0.0
        tax = v['tasa_renta'] / 100.0
        symbol = company.currency_id.symbol or '$'
        result = []
        for analytic, p in per.items():
            capital = v['capital_invertido'] * (p['ventas'] / total_sales) if total_sales else 0.0
            eva = p['uo'] * (1 - tax) - v['wacc'] / 100.0 * capital
            result.append({'name': analytic.display_name, 'ventas': round(p['ventas'], 2),
                           'utilidad_operacional': round(p['uo'], 2), 'eva': round(eva, 2),
                           'eva_fmt': fmt_money(eva, symbol, short=True)})
        result.sort(key=lambda r: r['eva'])
        return result[:12]

    @api.model
    def _bsc(self, data, month):
        company = data.company
        symbol = company.currency_id.symbol or '$'
        kpis = self._kpis(company).filtered('bsc_perspective')
        perspectives = []
        for code, name in self.env['gf.kpi']._fields['bsc_perspective'].selection:
            indicators = []
            for kpi in kpis.filtered(lambda k: k.bsc_perspective == code):
                value = self._kpi_value(kpi, data, month)
                target = kpi._get_target(company)
                zone = compute_zone(value, kpi.direction, *self._kpi_thresholds(kpi, company))
                indicators.append({
                    'id': kpi.id, 'code': kpi.code, 'name': kpi.name, 'value': round_or_none(value, 2),
                    'value_fmt': fmt_value(value, kpi.unit, symbol, short=True),
                    'target_fmt': fmt_value(target, kpi.unit, symbol, short=True) if target is not None else (
                        fmt_value(kpi.green_threshold, kpi.unit, symbol, short=True)
                        if kpi.green_threshold or kpi.red_threshold else '—'),
                    'zone': zone, 'available': value is not None,
                })
            scores = [ZONE_SCORE[i['zone']] for i in indicators if i['zone'] in ZONE_SCORE]
            perspectives.append({'code': code, 'name': name, 'indicators': indicators,
                                 'score': round(sum(scores) / len(scores), 1) if scores else None})
        return {'perspectives': perspectives}

    # ── Method KPIs (non accounting indicators of the Balanced Scorecard) ───

    def _invoice_domain(self, company, date_from, date_to, types=('out_invoice',)):
        return [('company_id', '=', company.id), ('state', '=', 'posted'), ('move_type', 'in', list(types)),
                ('invoice_date', '>=', date_from), ('invoice_date', '<=', date_to)]

    def _kpi_method_clientes_nuevos(self, data, month):
        company = data.company
        groups = self.env['account.move']._read_group(
            [('company_id', '=', company.id), ('state', '=', 'posted'), ('move_type', '=', 'out_invoice'),
             ('invoice_date', '<=', month_end(month))],
            groupby=['commercial_partner_id'], aggregates=['invoice_date:min'])
        return float(sum(1 for _p, first in groups if first and first >= month))

    def _kpi_method_recompra(self, data, month):
        company = data.company
        Move = self.env['account.move']
        current = {p.id for p, in Move._read_group(self._invoice_domain(company, month, month_end(month)),
                                                   groupby=['commercial_partner_id'])}
        if not current:
            return None
        before = {p.id for p, in Move._read_group(
            self._invoice_domain(company, add_months(month, -12), month - timedelta(days=1)) +
            [('commercial_partner_id', 'in', list(current))], groupby=['commercial_partner_id'])}
        return len(before) / len(current) * 100.0

    def _kpi_method_ticket_promedio(self, data, month):
        company = data.company
        [(total, count)] = self.env['account.move']._read_group(
            self._invoice_domain(company, month, month_end(month)), aggregates=['amount_untaxed_signed:sum', '__count'])
        return div(total, count)

    def _kpi_method_concentracion_top10(self, data, month):
        company = data.company
        groups = self.env['account.move']._read_group(
            self._invoice_domain(company, add_months(month, -11), month_end(month), ('out_invoice', 'out_refund')),
            groupby=['commercial_partner_id'], aggregates=['amount_untaxed_signed:sum'])
        amounts = sorted((a for _p, a in groups), reverse=True)
        total = sum(amounts)
        return div(sum(amounts[:10]), total) * 100 if total else None

    def _kpi_method_devoluciones(self, data, month):
        company = data.company
        Move = self.env['account.move']
        [(sales,)] = Move._read_group(self._invoice_domain(company, add_months(month, -11), month_end(month)),
                                      aggregates=['amount_untaxed_signed:sum'])
        [(refunds,)] = Move._read_group(
            self._invoice_domain(company, add_months(month, -11), month_end(month), ('out_refund',)),
            aggregates=['amount_untaxed_signed:sum'])
        return div(abs(refunds or 0.0), sales) * 100 if sales else None

    def _kpi_method_entregas_a_tiempo(self, data, month):
        if 'stock.picking' not in self.env:
            return None
        pickings = self.env['stock.picking'].search([
            ('company_id', '=', data.company.id), ('picking_type_code', '=', 'outgoing'), ('state', '=', 'done'),
            ('date_done', '>=', month), ('date_done', '<', add_months(month, 1))])
        if not pickings:
            return None
        on_time = pickings.filtered(lambda p: p.date_done <= (p.date_deadline or p.scheduled_date) + timedelta(days=1))
        return len(on_time) / len(pickings) * 100.0

    def _kpi_method_ciclo_pedido_entrega(self, data, month):
        if 'stock.picking' not in self.env or 'sale_id' not in self.env['stock.picking']._fields:
            return None
        pickings = self.env['stock.picking'].search([
            ('company_id', '=', data.company.id), ('picking_type_code', '=', 'outgoing'), ('state', '=', 'done'),
            ('sale_id', '!=', False), ('date_done', '>=', month), ('date_done', '<', add_months(month, 1))])
        days = [(p.date_done - p.sale_id.date_order).total_seconds() / 86400 for p in pickings if p.sale_id.date_order]
        return sum(days) / len(days) if days else None

    def _kpi_method_tiempo_compras(self, data, month):
        if 'stock.picking' not in self.env or 'purchase_id' not in self.env['stock.picking']._fields:
            return None
        pickings = self.env['stock.picking'].search([
            ('company_id', '=', data.company.id), ('picking_type_code', '=', 'incoming'), ('state', '=', 'done'),
            ('purchase_id', '!=', False), ('date_done', '>=', month), ('date_done', '<', add_months(month, 1))])
        days = [(p.date_done - (p.purchase_id.date_approve or p.purchase_id.date_order)).total_seconds() / 86400
                for p in pickings if p.purchase_id.date_approve or p.purchase_id.date_order]
        return sum(days) / len(days) if days else None

    def _kpi_method_cumplimiento_produccion(self, data, month):
        if 'mrp.production' not in self.env:
            return None
        productions = self.env['mrp.production'].search([
            ('company_id', '=', data.company.id), ('state', '=', 'done'),
            ('date_finished', '>=', month), ('date_finished', '<', add_months(month, 1))])
        if not productions:
            return None
        on_time = productions.filtered(lambda p: not p.date_deadline or p.date_finished <= p.date_deadline + timedelta(days=1))
        return len(on_time) / len(productions) * 100.0

    def _headcount(self, company):
        if 'hr.employee' not in self.env:
            return 0
        return self.env['hr.employee'].search_count([('company_id', '=', company.id)])

    def _kpi_method_rotacion_personal(self, data, month):
        if 'hr.employee' not in self.env or 'departure_date' not in self.env['hr.employee']._fields:
            return None
        Employee = self.env['hr.employee'].with_context(active_test=False)
        departures = Employee.search_count([('company_id', '=', data.company.id), ('active', '=', False),
                                            ('departure_date', '>=', add_months(month, -11)),
                                            ('departure_date', '<=', month_end(month))])
        headcount = self._headcount(data.company)
        return div(departures, headcount + departures / 2.0) * 100 if headcount else None

    def _kpi_method_ausentismo(self, data, month):
        if 'hr.leave' not in self.env:
            return None
        headcount = self._headcount(data.company)
        if not headcount:
            return None
        [(days,)] = self.env['hr.leave']._read_group(
            [('employee_company_id', '=', data.company.id), ('state', '=', 'validate'),
             ('request_date_from', '>=', month), ('request_date_from', '<=', month_end(month))],
            aggregates=['number_of_days:sum'])
        return div(days or 0.0, headcount * 21.0) * 100

    def _kpi_method_ventas_por_empleado(self, data, month):
        headcount = self._headcount(data.company)
        return div(self._variables(data, month)['ventas_12m'], headcount) if headcount else None

    def _kpi_method_ejecucion_presupuestal(self, data, month):
        company = data.company
        fy_start = month_start(company.compute_fiscalyear_dates(month)['date_from'])
        months = month_range(fy_start, month)
        budget = self._budget_data(company, months)
        if budget is None or not all(m in budget.overrides for m in months):
            return None
        real = sum(data.pl_month(m, actual=True)['ventas'] for m in months)
        planned = sum(budget.pl_month(m)['ventas'] for m in months)
        return div(real, planned) * 100 if planned else None

    # ── Variances with drill-down ───────────────────────────────────────────

    @api.model
    def _concept_components(self, data, concept):
        """[(rubro, factor)] so that concept = Σ factor × balance of the rubro (debit − credit)."""
        concept = (concept or '').strip()
        components = []
        if concept in PL_COMPOSITION:
            for kind, key, sign in PL_COMPOSITION[concept]:
                for rubro in data.rubros.values():
                    if (kind == 'group' and rubro.group == key) or (kind == 'code' and rubro.code == key):
                        income = rubro.group in ('ingreso_operacional', 'ingreso_no_operacional')
                        group_sign = 1.0 if (rubro.nature == 'credit') == income else -1.0
                        components.append((rubro, sign * group_sign * rubro._sign()))
            return components, VARIABLE_LABELS.get(concept, concept), concept in MORE_IS_BETTER_VARS
        rubro = data.rubros.get(concept.upper())
        if rubro:
            income = rubro.group in ('ingreso_operacional', 'ingreso_no_operacional', 'patrimonio',
                                     'pasivo_corriente', 'pasivo_no_corriente')
            return [(rubro, rubro._sign())], rubro.name, rubro.group in ('ingreso_operacional', 'ingreso_no_operacional')
        raise UserError(_("No reconozco el concepto «%s». Usa una variable (ventas, utilidad_neta, gastos_operacionales, "
                          "costo_ventas, ebitda...) o el código de un rubro.", concept))

    @api.model
    def _cube_items(self, company, components, date_from, date_to, groupby, statement='pl'):
        """{key: value of the concept} over the period, grouped by 'account_id' or 'partner_id' or 'rubro_id'."""
        factors = {rubro.id: factor for rubro, factor in components}
        domain = [('company_id', '=', company.id), ('rubro_id', 'in', list(factors))]
        if statement == 'pl':
            domain += [('date', '>=', month_start(date_from)), ('date', '<=', date_to)]
        else:
            domain += [('date', '<=', date_to)]
        result = defaultdict(float)
        group_fields = ['rubro_id'] + ([groupby] if groupby != 'rubro_id' else [])
        for row in self.env['gf.cube.line']._read_group(domain, groupby=group_fields, aggregates=['balance:sum']):
            rubro = row[0]
            key = row[1] if groupby != 'rubro_id' else rubro
            result[key] += factors[rubro.id] * row[-1]
        return result

    @api.model
    def _make_drill(self, company, name, date_from, date_to, account_ids=None, partner=None, rubro_ids=None,
                    product=None):
        domain = [('company_id', '=', company.id), ('parent_state', '=', 'posted'),
                  ('date', '>=', date_from), ('date', '<=', date_to)]
        if account_ids is None and rubro_ids:
            rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
            account_ids = [a for a, r in rubro_map.items() if r and r.id in rubro_ids]
        if account_ids is not None:
            domain.append(('account_id', 'in', list(account_ids)))
        if partner is not None:
            domain.append(('partner_id', '=', partner.id if partner else False))
        if product:
            domain.append(('product_id', '=', product.id))
        if company.gf_excluded_journal_ids:
            domain.append(('journal_id', 'not in', company.gf_excluded_journal_ids.ids))
        drill = self.env['gf.drill'].create({'name': name, 'company_id': company.id, 'domain': str(domain),
                                             'date_from': date_from, 'date_to': date_to})
        return drill

    @api.model
    def _explain_variance(self, company, concept, a_from, a_to, b_from=None, b_to=None, vs_budget=False, top=5):
        """Decompose the change of a concept between period A (analysed) and B (comparison or budget)."""
        data = self._load(company)
        symbol = company.currency_id.symbol or '$'
        components, label, more_is_better = self._concept_components(data, concept)
        statement = components[0][0].statement if components else 'pl'
        if not b_from and not vs_budget:
            length = len(month_range(a_from, a_to))
            b_from, b_to = add_months(a_from, -length), month_end(add_months(a_to, -length))
        by_rubro_a = self._cube_items(company, components, a_from, a_to, 'rubro_id', statement)
        total_a = sum(by_rubro_a.values())
        if vs_budget:
            budget = self.env['gf.budget']._budget_amounts(company, month_range(a_from, a_to))
            if not budget:
                raise UserError(_("No hay un presupuesto vigente para %s.", month_label_long(a_from)))
            by_rubro_b = defaultdict(float)
            for rubro, factor in components:
                amount = sum(budget.get(m, {}).get(rubro.code, 0.0) for m in month_range(a_from, a_to))
                by_rubro_b[rubro] += amount * factor * rubro._sign()
            comparison_label = _("presupuesto")
        else:
            by_rubro_b = self._cube_items(company, components, b_from, b_to, 'rubro_id', statement)
            comparison_label = f"{month_label(b_from)} – {month_label(b_to)}" if b_from != month_start(b_to) else month_label(b_from)
        total_b = sum(by_rubro_b.values())
        diff = total_a - total_b

        def ranked(items_a, items_b, name_fn, limit):
            keys = set(items_a) | set(items_b)
            rows = []
            for key in keys:
                va, vb = items_a.get(key, 0.0), items_b.get(key, 0.0)
                if abs(va - vb) < 0.5:
                    continue
                kind = 'nuevo' if abs(vb) < 0.5 else ('desaparecio' if abs(va) < 0.5 else 'variacion')
                rows.append({'key': key, 'name': name_fn(key), 'actual': round(va, 2), 'comparacion': round(vb, 2),
                             'variacion': round(va - vb, 2), 'tipo': kind,
                             'pct_del_cambio': round(div(va - vb, diff) * 100, 1) if diff else None})
            rows.sort(key=lambda r: -abs(r['variacion']))
            return rows[:limit]

        rubro_rows = ranked(by_rubro_a, by_rubro_b, lambda r: r.name, 10)
        result = {
            'concepto': label, 'periodo': f"{month_label(a_from)} – {month_label(a_to)}" if month_start(a_from) != month_start(a_to) else month_label(a_from),
            'comparacion': comparison_label,
            'actual': round(total_a, 2), 'actual_fmt': fmt_money(total_a, symbol),
            'valor_comparacion': round(total_b, 2), 'valor_comparacion_fmt': fmt_money(total_b, symbol),
            'variacion': round(diff, 2), 'variacion_fmt': fmt_money(diff, symbol),
            'variacion_pct': round(div(diff, abs(total_b)) * 100, 1) if total_b else None,
            'favorable': (diff >= 0) == more_is_better,
            'por_rubro': [dict(r, key=r['key'].code) for r in rubro_rows],
        }
        drill_all = self._make_drill(company, _("%(c)s · %(p)s", c=label, p=result['periodo']), a_from, a_to,
                                     rubro_ids=[r.id for r, _f in components])
        result['enlace_detalle'] = drill_all._url()
        if vs_budget:
            result['nota'] = _("El presupuesto está por rubro: el detalle por cuenta y tercero es solo del real.")
            explained = sum(r['variacion'] for r in rubro_rows[:top])
            result['porcentaje_explicado'] = round(div(explained, diff) * 100, 1) if diff else 100.0
            return self._clean(result)
        # Accounts
        acc_a = self._cube_items(company, components, a_from, a_to, 'account_id', statement)
        acc_b = self._cube_items(company, components, b_from, b_to, 'account_id', statement)
        account_rows = ranked(acc_a, acc_b, lambda a: f"{a.with_company(company).code} {a.name}", top)
        for row in account_rows:
            drill = self._make_drill(company, _("Cuenta %s", row['name']), a_from, a_to, account_ids=[row['key'].id])
            row['enlace'] = drill._url()
            row['key'] = row['key'].with_company(company).code
        # Partners (never for sensitive rubros: payroll goes aggregated)
        public = [(r, f) for r, f in components if not r.sensitive]
        partner_rows = []
        if public:
            par_a = self._cube_items(company, public, a_from, a_to, 'partner_id', statement)
            par_b = self._cube_items(company, public, b_from, b_to, 'partner_id', statement)
            partner_rows = ranked(par_a, par_b, lambda p: p.display_name if p else self.env._("Sin tercero"), top)
            for row in partner_rows:
                drill = self._make_drill(company, _("%(c)s · %(t)s", c=label, t=row['name']), a_from, a_to,
                                         rubro_ids=[r.id for r, _f in public], partner=row['key'] or False)
                row['enlace'] = drill._url()
                row['key'] = row['key'].id if row['key'] else False
        # Non recurring items: accounts with movement in at most 2 of the 12 previous months
        history = self.env['gf.cube.line']._read_group(
            [('company_id', '=', company.id), ('rubro_id', 'in', [r.id for r, _f in components]),
             ('date', '>=', add_months(a_from, -12)), ('date', '<', month_start(a_from))],
            groupby=['account_id', 'date:month'])
        months_by_account = defaultdict(int)
        for account, _month in history:
            months_by_account[account.with_company(company).code] += 1
        for row in account_rows:
            if row['tipo'] != 'desaparecio' and months_by_account.get(row['key'], 0) <= 2:
                row['no_recurrente'] = True
        explained = sum(r['variacion'] for r in account_rows[:top])
        result.update({
            'por_cuenta': account_rows, 'por_tercero': partner_rows,
            'porcentaje_explicado': round(div(explained, diff) * 100, 1) if diff else 100.0,
            'fuera_de_periodo': self._out_of_period(company, components, a_from, a_to),
        })
        if any(r.group == 'ingreso_operacional' for r, _f in components) and statement == 'pl':
            result['efectos_ventas'] = self._sales_effects(company, data, a_from, a_to, b_from, b_to, top)
        return self._clean(result)

    @api.model
    def _out_of_period(self, company, components, date_from, date_to):
        """Bills and invoices booked in the period whose document date belongs to an earlier period."""
        rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
        rubro_ids = {r.id for r, _f in components}
        account_ids = [a for a, r in rubro_map.items() if r and r.id in rubro_ids]
        if not account_ids:
            return None
        [(balance, count)] = self.env['account.move.line']._read_group(
            [('company_id', '=', company.id), ('parent_state', '=', 'posted'), ('account_id', 'in', account_ids),
             ('date', '>=', date_from), ('date', '<=', date_to), ('move_id.invoice_date', '<', date_from)],
            aggregates=['balance:sum', '__count'])
        if not count:
            return None
        symbol = company.currency_id.symbol or '$'
        drill = self.env['gf.drill'].create({
            'name': _("Causaciones de períodos anteriores"), 'company_id': company.id, 'date_from': date_from,
            'date_to': date_to,
            'domain': str([('company_id', '=', company.id), ('parent_state', '=', 'posted'),
                           ('account_id', 'in', account_ids), ('date', '>=', date_from), ('date', '<=', date_to),
                           ('move_id.invoice_date', '<', date_from)])})
        return {'apuntes': count, 'valor': round(abs(balance), 2), 'valor_fmt': fmt_money(abs(balance), symbol),
                'enlace': drill._url()}

    @api.model
    def _sales_by_product(self, company, data, date_from, date_to):
        rubro_ids = [r.id for r in data.rubros.values() if r.group == 'ingreso_operacional']
        rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
        account_ids = [a for a, r in rubro_map.items() if r and r.id in rubro_ids]
        base = [('company_id', '=', company.id), ('parent_state', '=', 'posted'), ('account_id', 'in', account_ids),
                ('date', '>=', date_from), ('date', '<=', date_to), ('product_id', '!=', False)]
        result = defaultdict(lambda: [0.0, 0.0])
        AML = self.env['account.move.line']
        for product, balance, qty in AML._read_group(base + [('balance', '<', 0)], groupby=['product_id'],
                                                     aggregates=['balance:sum', 'quantity:sum']):
            result[product][0] += -balance
            result[product][1] += qty
        for product, balance, qty in AML._read_group(base + [('balance', '>', 0)], groupby=['product_id'],
                                                     aggregates=['balance:sum', 'quantity:sum']):
            result[product][0] -= balance
            result[product][1] -= qty
        return result

    @api.model
    def _sales_effects(self, company, data, a_from, a_to, b_from, b_to, top=5):
        """Price, volume and mix effects of the sales change, over products sold in both periods."""
        symbol = company.currency_id.symbol or '$'
        sa = self._sales_by_product(company, data, a_from, a_to)
        sb = self._sales_by_product(company, data, b_from, b_to)
        common = [p for p in set(sa) & set(sb) if sa[p][1] > 0 and sb[p][1] > 0]
        new = [p for p in sa if p not in sb or sb[p][1] <= 0]
        lost = [p for p in sb if p not in sa or sa[p][1] <= 0]
        qa = sum(sa[p][1] for p in common)
        qb = sum(sb[p][1] for p in common)
        rev_b = sum(sb[p][0] for p in common)
        avg_b = div(rev_b, qb) or 0.0
        price = sum((sa[p][0] / sa[p][1] - sb[p][0] / sb[p][1]) * sa[p][1] for p in common)
        mix = sum(sb[p][0] / sb[p][1] * sa[p][1] for p in common) - qa * avg_b
        volume = (qa - qb) * avg_b
        new_value = sum(sa[p][0] for p in new)
        lost_value = -sum(sb[p][0] for p in lost)
        products = []
        for p in common:
            effect = sa[p][0] - sb[p][0]
            products.append({'producto': p.display_name, 'variacion': round(effect, 2),
                             'precio_actual': round(sa[p][0] / sa[p][1], 2),
                             'precio_anterior': round(sb[p][0] / sb[p][1], 2),
                             'cantidad_actual': round(sa[p][1], 2), 'cantidad_anterior': round(sb[p][1], 2)})
        products.sort(key=lambda r: -abs(r['variacion']))
        effects = [('efecto_precio', price), ('efecto_volumen', volume), ('efecto_mezcla', mix),
                   ('productos_nuevos', new_value), ('productos_que_no_se_vendieron', lost_value)]
        return {
            **{k: round(v, 2) for k, v in effects}, **{f'{k}_fmt': fmt_money(v, symbol) for k, v in effects},
            'productos': products[:top],
            'nota': _("Calculado sobre los apuntes de ingresos con producto; los ingresos sin producto no entran."),
        }

    # ── Drill-down ──────────────────────────────────────────────────────────

    @api.model
    def action_drill(self, params):
        """Open the journal items behind a figure of the dashboard."""
        company = self._get_company(params.get('company_id'))
        month = parse_period(params.get('period'), month_start(fields.Date.context_today(self)))
        months = int(params.get('months') or 1)
        date_from = add_months(month, -(months - 1))
        date_to = month_end(month)
        data = self._load(company)
        concept = params.get('concept') or 'utilidad_neta'
        if concept in PL_COMPOSITION or concept.upper() in data.rubros:
            components, label, _better = self._concept_components(data, concept)
            if components and components[0][0].statement == 'bs':
                date_from = fields.Date.to_date('1900-01-01')
            drill = self._make_drill(company, label, date_from, date_to, rubro_ids=[r.id for r, _f in components])
        else:
            label = VARIABLE_LABELS.get(concept, concept)
            drill = self._make_drill(company, label, date_from, date_to)
        return drill.action_open_lines()

    # ── Dynamic queries ─────────────────────────────────────────────────────

    @api.model
    def _run_query(self, company, measure, group_by='mes', date_from=None, date_to=None, chart_type=None,
                   limit=15, unit=None):
        """Data of a dynamic query: measure is a variable, a rubro code or (grouped by month) a formula."""
        if group_by not in GROUP_BY_OPTIONS:
            raise UserError(_("Agrupación no válida: usa %s.", ', '.join(GROUP_BY_OPTIONS)))
        data = self._load(company)
        symbol = company.currency_id.symbol or '$'
        today = month_start(fields.Date.context_today(self))
        date_to = month_end(parse_period(date_to, today))
        date_from = parse_period(date_from, add_months(date_to, -11))
        measure = (measure or '').strip()
        if group_by == 'mes':
            labels, values = [], []
            context_names = set(self._variable_names())
            for m in month_range(date_from, date_to):
                variables = self._variables(data, m)
                try:
                    value = safe_eval(measure, self._formula_context(variables)) if measure not in variables \
                        else variables[measure]
                except ZeroDivisionError:
                    value = None
                except Exception as e:  # noqa: BLE001
                    raise UserError(_("La medida «%(m)s» no es válida: %(e)s. Variables disponibles: %(v)s",
                                      m=measure, e=e, v=', '.join(sorted(n for n in context_names if not n.startswith('r_'))[:60])))
                labels.append(month_label(m))
                values.append(round_or_none(float(value), 2) if is_number(value) else None)
            unit = unit or self._guess_unit(measure)
            return {'labels': labels, 'series': [{'name': VARIABLE_LABELS.get(measure, measure), 'data': values}],
                    'chart_type': chart_type or 'line', 'unit': unit,
                    'rows': [{'label': l, 'value': v, 'fmt': fmt_value(v, unit, symbol)} for l, v in zip(labels, values)],
                    'formula': measure, 'saveable': True}
        components, label, _better = self._concept_components(data, measure)
        rubro_ids = [r.id for r, _f in components]
        items = []
        if group_by in ('rubro', 'cuenta', 'tercero'):
            field = {'rubro': 'rubro_id', 'cuenta': 'account_id', 'tercero': 'partner_id'}[group_by]
            if group_by == 'tercero':
                components = [(r, f) for r, f in components if not r.sensitive]
            grouped = self._cube_items(company, components, date_from, date_to, field, components[0][0].statement if components else 'pl')
            for key, value in grouped.items():
                if group_by == 'cuenta':
                    name = f"{key.with_company(company).code} {key.name}"
                else:
                    name = key.display_name if key else self.env._("Sin tercero")
                items.append((name, value))
        elif group_by == 'producto':
            rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
            factors = {r.id: f for r, f in components}
            accounts = {a: factors[r.id] for a, r in rubro_map.items() if r and r.id in factors}
            for product, account, balance in self.env['account.move.line']._read_group(
                    [('company_id', '=', company.id), ('parent_state', '=', 'posted'),
                     ('account_id', 'in', list(accounts)), ('date', '>=', date_from), ('date', '<=', date_to),
                     ('product_id', '!=', False)], groupby=['product_id', 'account_id'], aggregates=['balance:sum']):
                items.append((product.display_name, accounts[account.id] * balance))
            merged = defaultdict(float)
            for name, value in items:
                merged[name] += value
            items = list(merged.items())
        elif group_by == 'analitica':
            rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
            factors = {r.id: f for r, f in components}
            accounts = {a: factors[r.id] for a, r in rubro_map.items() if r and r.id in factors}
            merged = defaultdict(float)
            for analytic, account, amount in self._analytic_groups(
                    company, [('company_id', '=', company.id), ('general_account_id', 'in', list(accounts)),
                              ('date', '>=', date_from), ('date', '<=', date_to)], ['general_account_id']):
                merged[analytic.display_name] += accounts[account.id] * -amount
            items = list(merged.items())
        items = [(n, v) for n, v in items if abs(v) >= 0.5]
        items.sort(key=lambda x: -abs(x[1]))
        if len(items) > limit:
            rest = sum(v for _n, v in items[limit:])
            items = items[:limit] + [(_("Otros"), rest)]
        labels = [n for n, _v in items]
        values = [round(v, 2) for _n, v in items]
        return {'labels': labels, 'series': [{'name': label, 'data': values}],
                'chart_type': chart_type or ('bar' if group_by != 'rubro' else 'pie'), 'unit': 'currency',
                'rows': [{'label': n, 'value': v, 'fmt': fmt_money(v, symbol)} for n, v in zip(labels, values)],
                'periodo': f"{month_label(date_from)} – {month_label(date_to)}", 'saveable': False,
                'drill_rubro_ids': rubro_ids}

    @api.model
    def _guess_unit(self, measure):
        kpi = self.env['gf.kpi'].search([('formula', '=', measure)], limit=1)
        if kpi:
            return kpi.unit
        if '*100' in measure.replace(' ', '') or '* 100' in measure:
            return 'pct'
        if '365' in measure:
            return 'days'
        if '/' in measure:
            return 'ratio'
        return 'currency'
