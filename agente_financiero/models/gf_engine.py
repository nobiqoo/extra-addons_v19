# -*- coding: utf-8 -*-
"""
Deterministic financial engine. Every figure shown in the dashboard or given to
the AI agent comes from here; the AI only chooses which calculation to request
and explains the result.

Values of a rubro are expressed in its nature: assets, costs and expenses
positive when debit; liabilities, equity and income positive when credit.
"""
import math
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools.safe_eval import safe_eval

from .gf_tools import (ZONE_SCORE, add_months, compute_zone, div, fmt_money, fmt_value, is_number,
                       month_label, month_label_long, month_range, month_start, parse_period, round_or_none)
from .gf_kpi import KPI_CATEGORIES

PL_VARIABLES = [
    'ventas', 'costo_ventas', 'utilidad_bruta', 'gastos_personal', 'gastos_admin', 'gastos_ventas',
    'depreciacion', 'gastos_operacionales', 'utilidad_operacional', 'ebitda', 'ingresos_no_operacionales',
    'ingresos_fin', 'gastos_no_operacionales', 'gastos_fin', 'utilidad_antes_impuestos', 'impuesto_renta',
    'utilidad_neta',
]
BS_VARIABLES = [
    'caja', 'inversiones', 'cartera', 'otras_cxc', 'inventarios', 'activo_corriente', 'activos_fijos',
    'activo_no_corriente', 'activo_total', 'proveedores', 'obligaciones_financieras', 'obligaciones_laborales',
    'impuestos_pagar', 'pasivo_corriente', 'pasivo_no_corriente', 'pasivo_total', 'patrimonio',
    'utilidades_retenidas', 'capital_trabajo', 'deuda_neta', 'ktno', 'capital_invertido',
]
AVG_VARIABLES = ['inventarios', 'cartera', 'proveedores', 'activo_total', 'obligaciones_financieras', 'patrimonio']
OTHER_VARIABLES = [
    'utilidad_ejercicio', 'compras_12m', 'ventas_credito_12m', 'gasto_diario', 'tasa_renta', 'ke', 'kd', 'wacc',
    'uodi_12m', 'eva_12m', 'z_score', 'multiplo', 'precio_accion', 'numero_acciones', 'caja_minima',
    'meses_historia', 'valor_empresa',
]
# P&L variables as signed sums of rubro groups / codes (used for drill-down and variances)
PL_COMPOSITION = {
    'ventas': [('group', 'ingreso_operacional', 1)],
    'costo_ventas': [('group', 'costo', 1)],
    'utilidad_bruta': [('group', 'ingreso_operacional', 1), ('group', 'costo', -1)],
    'gastos_operacionales': [('group', 'gasto_operacional', 1)],
    'gastos_personal': [('code', 'GASTO_PERSONAL', 1)],
    'gastos_admin': [('code', 'GASTO_ADMIN', 1)],
    'gastos_ventas': [('code', 'GASTO_VENTAS', 1)],
    'depreciacion': [('code', 'DEPRECIACION', 1)],
    'utilidad_operacional': [('group', 'ingreso_operacional', 1), ('group', 'costo', -1),
                             ('group', 'gasto_operacional', -1)],
    'ebitda': [('group', 'ingreso_operacional', 1), ('group', 'costo', -1), ('group', 'gasto_operacional', -1),
               ('code', 'DEPRECIACION', 1)],
    'gastos_fin': [('code', 'GASTOS_FIN', 1)],
    'ingresos_no_operacionales': [('group', 'ingreso_no_operacional', 1)],
    'gastos_no_operacionales': [('group', 'gasto_no_operacional', 1)],
    'utilidad_antes_impuestos': [('group', 'ingreso_operacional', 1), ('group', 'costo', -1),
                                 ('group', 'gasto_operacional', -1), ('group', 'ingreso_no_operacional', 1),
                                 ('group', 'gasto_no_operacional', -1)],
    'utilidad_neta': [('group', 'ingreso_operacional', 1), ('group', 'costo', -1), ('group', 'gasto_operacional', -1),
                      ('group', 'ingreso_no_operacional', 1), ('group', 'gasto_no_operacional', -1),
                      ('group', 'impuesto', -1)],
}
VARIABLE_LABELS = {
    'ventas': 'Ventas netas', 'costo_ventas': 'Costo de ventas', 'utilidad_bruta': 'Utilidad bruta',
    'gastos_personal': 'Gastos de personal', 'gastos_admin': 'Gastos de administración',
    'gastos_ventas': 'Gastos de ventas', 'depreciacion': 'Depreciaciones y amortizaciones',
    'gastos_operacionales': 'Gastos operacionales', 'utilidad_operacional': 'Utilidad operacional',
    'ebitda': 'EBITDA', 'ingresos_no_operacionales': 'Ingresos no operacionales', 'ingresos_fin': 'Ingresos financieros',
    'gastos_no_operacionales': 'Gastos no operacionales', 'gastos_fin': 'Gastos financieros',
    'utilidad_antes_impuestos': 'Utilidad antes de impuestos', 'impuesto_renta': 'Impuesto de renta',
    'utilidad_neta': 'Utilidad neta', 'caja': 'Caja y bancos', 'cartera': 'Cartera de clientes',
    'inventarios': 'Inventarios', 'activo_corriente': 'Activo corriente', 'activo_total': 'Activo total',
    'proveedores': 'Proveedores', 'obligaciones_financieras': 'Obligaciones financieras',
    'pasivo_corriente': 'Pasivo corriente', 'pasivo_total': 'Pasivo total', 'patrimonio': 'Patrimonio',
    'capital_trabajo': 'Capital de trabajo', 'deuda_neta': 'Deuda financiera neta',
}
HEALTH_CATEGORIES = [
    ('liquidez', 'Liquidez', 'gf_weight_liquidity'),
    ('rentabilidad', 'Rentabilidad', 'gf_weight_profitability'),
    ('endeudamiento', 'Endeudamiento', 'gf_weight_debt'),
    ('gestion', 'Gestión', 'gf_weight_management'),
    ('riesgo', 'Riesgo (Z-Score)', 'gf_weight_risk'),
]
Z_DEFINITIONS = {
    # version: (coefficients x1..x5, constant, (distress below, safe from))
    'z2': ((6.56, 3.26, 6.72, 1.05, 0.0), 0.0, (1.1, 2.6)),
    'z2_em': ((6.56, 3.26, 6.72, 1.05, 0.0), 3.25, (4.35, 5.85)),
    'z1': ((0.717, 0.847, 3.107, 0.420, 0.998), 0.0, (1.23, 2.9)),
    'z0': ((1.2, 1.4, 3.3, 0.6, 1.0), 0.0, (1.81, 2.99)),
}


class GfData:
    """Monthly rubro values of a company, loaded once per request."""

    def __init__(self, company, rubros, mov, first_month, last_month, analytic=False):
        self.company = company
        self.rubros = rubros            # {code: rubro record}
        self.mov = mov                  # {month: {code: value in rubro nature}}
        self.first_month = first_month
        self.last_month = last_month
        self.analytic = analytic
        self._bal = {}
        self._pl_cum = {}
        self._vars = {}
        self._pl = {}
        self.overrides = {}             # {month: {code: value}} replaces the P&L movement (budget, scenario)

    def months(self):
        return month_range(self.first_month, self.last_month) if self.first_month else []

    def movement(self, month, code):
        if month in self.overrides and code in self.overrides[month]:
            return self.overrides[month][code]
        return self.mov.get(month, {}).get(code, 0.0)

    def balance(self, month):
        """{code: cumulative balance at month end} of the balance sheet rubros."""
        if month in self._bal:
            return self._bal[month]
        result = defaultdict(float)
        if self.first_month and month >= self.first_month:
            prev = add_months(month, -1)
            base = self.balance(prev) if prev >= self.first_month else {}
            result.update(base)
            for code, value in self.mov.get(month, {}).items():
                if self.rubros[code].statement == 'bs':
                    result[code] += value
        self._bal[month] = result
        return result

    def pl_cumulative(self, month):
        """Net income accumulated since the first month (not closed P&L belongs to equity)."""
        if month in self._pl_cum:
            return self._pl_cum[month]
        total = 0.0
        if self.first_month and month >= self.first_month:
            prev = add_months(month, -1)
            total = (self.pl_cumulative(prev) if prev >= self.first_month else 0.0) + self.pl_month(month, actual=True)['utilidad_neta']
        self._pl_cum[month] = total
        return total

    def pl_month(self, month, actual=False):
        key = (month, actual)
        if key not in self._pl:
            self._pl[key] = self._compute_pl_month(month, actual)
        return self._pl[key]

    def _compute_pl_month(self, month, actual):
        groups = defaultdict(float)
        codes = defaultdict(float)
        for code, rubro in self.rubros.items():
            if rubro.statement != 'pl':
                continue
            value = self.mov.get(month, {}).get(code, 0.0) if actual else self.movement(month, code)
            if not value:
                continue
            income = rubro.group in ('ingreso_operacional', 'ingreso_no_operacional')
            sign = 1.0 if (rubro.nature == 'credit') == income else -1.0
            groups[rubro.group] += sign * value
            codes[code] += value
        ventas = groups['ingreso_operacional']
        costo = groups['costo']
        gastos_op = groups['gasto_operacional']
        depreciacion = codes['DEPRECIACION']
        ing_no = groups['ingreso_no_operacional']
        gas_no = groups['gasto_no_operacional']
        impuesto = groups['impuesto']
        utilidad_bruta = ventas - costo
        utilidad_operacional = utilidad_bruta - gastos_op
        uai = utilidad_operacional + ing_no - gas_no
        return {
            'ventas': ventas, 'costo_ventas': costo, 'utilidad_bruta': utilidad_bruta,
            'gastos_personal': codes['GASTO_PERSONAL'], 'gastos_admin': codes['GASTO_ADMIN'],
            'gastos_ventas': codes['GASTO_VENTAS'], 'depreciacion': depreciacion,
            'gastos_operacionales': gastos_op, 'utilidad_operacional': utilidad_operacional,
            'ebitda': utilidad_operacional + depreciacion, 'ingresos_no_operacionales': ing_no,
            'ingresos_fin': codes['INGRESOS_FIN'], 'gastos_no_operacionales': gas_no,
            'gastos_fin': codes['GASTOS_FIN'], 'utilidad_antes_impuestos': uai, 'impuesto_renta': impuesto,
            'utilidad_neta': uai - impuesto,
        }


class GfEngine(models.AbstractModel):
    _name = 'gf.engine'
    _description = 'Motor financiero del Agente Financiero'

    # ── Access ──────────────────────────────────────────────────────────────

    @api.model
    def _check_gf_access(self):
        if not self.env.user.has_group('agente_financiero.group_gf_user'):
            raise AccessError(_("No tiene permiso para consultar el Agente Financiero."))

    @api.model
    def _get_company(self, company_id=None):
        self._check_gf_access()
        if not company_id:
            return self.env.company
        company = self.env['res.company'].browse(int(company_id))
        if company not in self.env.user.company_ids:
            raise AccessError(_("No tiene acceso a la compañía solicitada."))
        return company

    # ── Data ────────────────────────────────────────────────────────────────

    @api.model
    def _load(self, company, analytic_ids=None):
        cache = self.env.context.get('gf_cache')
        key = (company.id, tuple(sorted(analytic_ids or [])))
        if cache is not None and key in cache:
            return cache[key]
        rubros = {r.code: r for r in self.env['gf.rubro'].with_context(active_test=False).search([])}
        mov = defaultdict(lambda: defaultdict(float))
        if analytic_ids:
            rubro_map = self.env['gf.rubro.mapping'].sudo()._account_rubro_map(company)
            groups = self._analytic_groups(
                company, [('company_id', '=', company.id), ('general_account_id', '!=', False)],
                ['general_account_id', 'date:month'], analytic_ids)
            for _analytic, account, month, amount in groups:
                rubro = rubro_map.get(account.id)
                if rubro and rubro.statement == 'pl':
                    mov[month][rubro.code] += -amount * rubro._sign()
        else:
            self.env['gf.cube.line']._ensure_fresh(company)
            groups = self.env['gf.cube.line']._read_group(
                [('company_id', '=', company.id), ('rubro_id', '!=', False)],
                groupby=['rubro_id', 'date:month'], aggregates=['balance:sum'])
            for rubro, month, balance in groups:
                if rubro.statement in ('bs', 'pl'):
                    mov[month][rubro.code] += balance * rubro._sign()
        months = sorted(mov)
        today = month_start(fields.Date.context_today(self))
        data = GfData(company, rubros, mov, months[0] if months else None,
                      max(months[-1], today) if months else None, analytic=bool(analytic_ids))
        if cache is not None:
            cache[key] = data
        return data

    @api.model
    def _analytic_groups(self, company, domain, groupby, analytic_ids=None):
        """Read groups of account.analytic.line over every analytic plan column (each root plan has its own
        column: account_id for the project plan, x_plan<id>_id for the others). The analytic account is
        returned first in each row."""
        Line = self.env['account.analytic.line']
        accounts = self.env['account.analytic.account'].browse(analytic_ids or [])
        plans = accounts.root_plan_id if analytic_ids else self.env['account.analytic.plan'].search([('parent_id', '=', False)])
        rows = []
        for plan in plans:
            column = plan._column_name()
            if column not in Line._fields:
                continue
            plan_domain = [(column, 'in', accounts.filtered(lambda a: a.root_plan_id == plan).ids)] if analytic_ids \
                else [(column, '!=', False)]
            rows += Line._read_group(domain + plan_domain, groupby=[column] + groupby, aggregates=['amount:sum'])
        return rows

    @api.model
    def _variable_names(self):
        names = list(PL_VARIABLES) + list(BS_VARIABLES) + list(OTHER_VARIABLES)
        for var in PL_VARIABLES:
            names += [f'{var}_12m', f'{var}_ytd', f'{var}_3m']
        names += [f'{var}_promedio' for var in AVG_VARIABLES]
        names += [f'r_{code}' for code in self.env['gf.rubro'].with_context(active_test=False).search([]).mapped('code')]
        return names

    @api.model
    def _formula_context(self, variables):
        return dict(variables, abs=abs, min=min, max=max, round=round)

    @api.model
    def _variables(self, data, month):
        """All the engine variables of a month (P&L of the month, balances at month end)."""
        key = month
        if key in data._vars:
            return data._vars[key]
        company = data.company
        v = {}
        pl = data.pl_month(month)
        v.update(pl)
        fy_start = month_start(company.compute_fiscalyear_dates(month)['date_from'])
        windows = {
            '12m': month_range(add_months(month, -11), month),
            '3m': month_range(add_months(month, -2), month),
            'ytd': month_range(fy_start, month),
        }
        pls = {m: (pl if m == month else data.pl_month(m)) for w in windows.values() for m in w}
        for suffix, months in windows.items():
            for var in PL_VARIABLES:
                v[f'{var}_{suffix}'] = sum(pls[m][var] for m in months)

        def bs(m):
            bal = data.balance(m)
            groups = defaultdict(float)
            for code, value in bal.items():
                groups[data.rubros[code].group] += value
            pl_cum = data.pl_cumulative(m)
            r = {
                'caja': bal.get('CAJA', 0.0), 'inversiones': bal.get('INVERSIONES', 0.0),
                'cartera': bal.get('CARTERA', 0.0), 'otras_cxc': bal.get('OTRAS_CXC', 0.0),
                'inventarios': bal.get('INVENTARIOS', 0.0), 'activos_fijos': bal.get('ACTIVOS_FIJOS', 0.0),
                'activo_corriente': groups['activo_corriente'], 'activo_no_corriente': groups['activo_no_corriente'],
                'proveedores': bal.get('PROVEEDORES', 0.0),
                'obligaciones_financieras': sum(val for code, val in bal.items() if code.startswith('OBLIG_FIN')),
                'obligaciones_laborales': bal.get('OBLIG_LABORALES', 0.0),
                'impuestos_pagar': bal.get('IMPUESTOS_PAGAR', 0.0),
                'pasivo_corriente': groups['pasivo_corriente'], 'pasivo_no_corriente': groups['pasivo_no_corriente'],
                'patrimonio': groups['patrimonio'] + pl_cum,
                'utilidades_retenidas': bal.get('UTILIDADES_RETENIDAS', 0.0) + bal.get('UTILIDAD_EJERCICIO', 0.0) + pl_cum,
            }
            r['activo_total'] = r['activo_corriente'] + r['activo_no_corriente']
            r['pasivo_total'] = r['pasivo_corriente'] + r['pasivo_no_corriente']
            r['capital_trabajo'] = r['activo_corriente'] - r['pasivo_corriente']
            r['deuda_neta'] = r['obligaciones_financieras'] - r['caja']
            r['ktno'] = r['cartera'] + r['inventarios'] - r['proveedores']
            r['capital_invertido'] = r['ktno'] + r['activos_fijos']
            return r

        current = bs(month)
        v.update(current)
        v['utilidad_ejercicio'] = v['utilidad_neta_ytd']
        v['utilidades_retenidas'] -= v['utilidad_neta_ytd']
        first = data.first_month or month
        avg_months = [m for m in month_range(add_months(month, -12), month) if m >= first] or [month]
        snapshots = {m: (current if m == month else bs(m)) for m in avg_months}
        for var in AVG_VARIABLES:
            v[f'{var}_promedio'] = sum(snapshots[m][var] for m in avg_months) / len(avg_months)
        start = snapshots[avg_months[0]]
        v['compras_12m'] = v['costo_ventas_12m'] + current['inventarios'] - start['inventarios']
        v['ventas_credito_12m'] = v['ventas_12m'] * (company.gf_credit_sales_pct or 0.0) / 100.0
        v['gasto_diario'] = (v['costo_ventas_3m'] + v['gastos_operacionales_3m'] - v['depreciacion_3m']) / 90.0
        v['meses_historia'] = len([m for m in windows['12m'] if m >= first])
        # Valuation and cost of capital
        tax = (company.gf_tax_rate or 0.0) / 100.0
        ke = (company.gf_equity_cost or 0.0) / 100.0
        v['tasa_renta'] = tax * 100
        v['ke'] = ke * 100
        kd = div(v['gastos_fin_12m'], v['obligaciones_financieras_promedio'])
        v['kd'] = kd * 100 if kd is not None else 0.0
        debt, equity = max(v['obligaciones_financieras'], 0.0), max(v['patrimonio'], 0.0)
        wacc = ke
        if debt + equity > 0:
            wacc = debt / (debt + equity) * (kd or 0.0) * (1 - tax) + equity / (debt + equity) * ke
        v['wacc'] = wacc * 100
        v['uodi_12m'] = v['utilidad_operacional_12m'] * (1 - tax)
        v['eva_12m'] = v['uodi_12m'] - wacc * v['capital_invertido']
        v['multiplo'] = company.gf_ebitda_multiple or 0.0
        v['valor_empresa'] = v['ebitda_12m'] * v['multiplo'] - v['deuda_neta']
        v['precio_accion'] = company.gf_share_price or 0.0
        v['numero_acciones'] = company.gf_share_count or 0.0
        v['caja_minima'] = company.gf_min_cash or 0.0
        v['z_score'] = self._z_score(company, v)['value'] if not data.analytic else None
        if data.analytic:
            # By analytic account there is no balance sheet: the ratios that need it give "no data"
            for var in BS_VARIABLES + [f'{a}_promedio' for a in AVG_VARIABLES] + [
                    'compras_12m', 'kd', 'wacc', 'eva_12m', 'z_score', 'valor_empresa', 'utilidades_retenidas']:
                v[var] = None
        for code, rubro in data.rubros.items():
            if rubro.statement == 'pl':
                v[f'r_{code}'] = data.movement(month, code)
            elif rubro.statement == 'bs':
                v[f'r_{code}'] = data.balance(month).get(code, 0.0)
        data._vars[key] = v
        return v

    @api.model
    def _z_score(self, company, v):
        coefficients, constant, (low, high) = Z_DEFINITIONS[company.gf_z_version or 'z2']
        if v.get('activo_total') is None:
            return {'value': None, 'x': [None] * 5, 'zone': 'sin_dato', 'low': low, 'high': high}
        total_assets = v['activo_total']
        x = [
            div(v['capital_trabajo'], total_assets),
            div(v['utilidades_retenidas'], total_assets),
            div(v['utilidad_operacional_12m'], total_assets),
            div(v['patrimonio'], v['pasivo_total']),
            div(v['ventas_12m'], total_assets),
        ]
        if any(xi is None for xi, c in zip(x, coefficients) if c):
            return {'value': None, 'x': x, 'zone': 'sin_dato', 'low': low, 'high': high}
        value = constant + sum(c * (xi or 0.0) for c, xi in zip(coefficients, x))
        zone = 'sana' if value > high else ('riesgo' if value < low else 'atencion')
        return {'value': value, 'x': x, 'zone': zone, 'low': low, 'high': high}

    # ── KPIs ────────────────────────────────────────────────────────────────

    @api.model
    def _kpis(self, company):
        return self.env['gf.kpi'].search(['|', ('company_id', '=', False), ('company_id', '=', company.id)])

    @api.model
    def _kpi_thresholds(self, kpi, company):
        if kpi.code == 'z_score':
            _coef, _const, (low, high) = Z_DEFINITIONS[company.gf_z_version or 'z2']
            return high, low
        return kpi.green_threshold, kpi.red_threshold

    @api.model
    def _kpi_value(self, kpi, data, month):
        if kpi.compute_type == 'method':
            method = getattr(self, f'_kpi_method_{kpi.method}', None)
            if not method:
                return None
            try:
                value = method(data, month)
            except Exception:  # noqa: BLE001 - a missing module gives "no data"
                return None
            return value if is_number(value) else None
        variables = self._variables(data, month)
        try:
            value = safe_eval(kpi.formula, self._formula_context(variables))
        except ZeroDivisionError:
            return None
        except Exception:  # noqa: BLE001
            return None
        return float(value) if is_number(value) else None

    @api.model
    def _kpi_snapshot(self, kpi, data, month, budget_data=None, history=24):
        company = data.company
        symbol = company.currency_id.symbol or '$'
        value = self._kpi_value(kpi, data, month)
        prev = self._kpi_value(kpi, data, add_months(month, -1))
        ly = self._kpi_value(kpi, data, add_months(month, -12))
        budget = None
        if budget_data is not None and month in budget_data.overrides:
            budget = self._kpi_value(kpi, budget_data, month)
        target = kpi._get_target(company)
        labels, series, series_ly, series_budget = [], [], [], []
        if history:
            for m in month_range(add_months(month, -(history - 1)), month):
                labels.append(month_label(m))
                series.append(round_or_none(self._kpi_value(kpi, data, m), 4))
                series_ly.append(round_or_none(self._kpi_value(kpi, data, add_months(m, -12)), 4))
                series_budget.append(round_or_none(self._kpi_value(kpi, budget_data, m), 4)
                                     if budget_data is not None and m in budget_data.overrides else None)
        green, red = self._kpi_thresholds(kpi, company)
        zone = compute_zone(value, kpi.direction, green, red)
        delta_prev = div((value - prev), abs(prev)) * 100 if is_number(value) and is_number(prev) and prev else None
        return {
            'id': kpi.id, 'code': kpi.code, 'name': kpi.name, 'category': kpi.category,
            'category_name': dict(KPI_CATEGORIES).get(kpi.category), 'unit': kpi.unit,
            'direction': kpi.direction, 'green': green, 'red': red,
            'value': round_or_none(value, 4), 'value_fmt': fmt_value(value, kpi.unit, symbol, short=True),
            'prev': round_or_none(prev, 4), 'prev_fmt': fmt_value(prev, kpi.unit, symbol, short=True),
            'ly': round_or_none(ly, 4), 'ly_fmt': fmt_value(ly, kpi.unit, symbol, short=True),
            'budget': round_or_none(budget, 4), 'budget_fmt': fmt_value(budget, kpi.unit, symbol, short=True),
            'target': round_or_none(target, 4), 'target_fmt': fmt_value(target, kpi.unit, symbol, short=True),
            'delta_prev_pct': round_or_none(delta_prev, 1),
            'zone': zone, 'simple_text': kpi.simple_text or '', 'action_text': kpi.action_text or '',
            'formula_text': kpi.formula_text or kpi.formula or '', 'chart_type': kpi.chart_type,
            'bsc_perspective': kpi.bsc_perspective or False,
            'series': {'labels': labels, 'value': series, 'ly': series_ly, 'budget': series_budget,
                       'target': round_or_none(target, 4)},
        }

    @api.model
    def _budget_data(self, company, months, analytic_ids=None):
        overrides = self.env['gf.budget']._budget_amounts(company, months)
        if not overrides:
            return None
        base = self._load(company, analytic_ids)
        budget = GfData(company, base.rubros, base.mov, base.first_month, base.last_month, base.analytic)
        budget.overrides = overrides
        return budget

    @api.model
    def _health(self, company, snapshots, z_zone):
        categories = []
        total = weight_sum = 0.0
        for code, name, weight_field in HEALTH_CATEGORIES:
            weight = getattr(company, weight_field) or 0.0
            if code == 'riesgo':
                zones = [z_zone]
            else:
                zones = [s['zone'] for s in snapshots if s['category'] == code and s.get('in_score')]
            scores = [ZONE_SCORE[z] for z in zones if z in ZONE_SCORE]
            score = sum(scores) / len(scores) if scores else None
            zone = 'sin_dato' if score is None else ('sana' if score >= 70 else ('atencion' if score >= 40 else 'riesgo'))
            categories.append({'code': code, 'name': name, 'score': round_or_none(score, 1), 'zone': zone,
                               'weight': weight})
            if score is not None and weight:
                total += score * weight
                weight_sum += weight
        score = total / weight_sum if weight_sum else None
        zone = 'sin_dato' if score is None else ('sana' if score >= 70 else ('atencion' if score >= 40 else 'riesgo'))
        return {'score': round_or_none(score, 1), 'zone': zone, 'categories': categories}

    # ── Recommendations with impact in money ────────────────────────────────

    @api.model
    def _recommendations(self, company, snapshots, v):
        symbol = company.currency_id.symbol or '$'
        by_code = {s['code']: s for s in snapshots}
        result = []

        def add(code, title, text, impact):
            snap = by_code.get(code)
            if not snap or snap['zone'] in ('sana', 'sin_dato') or not is_number(impact) or impact <= 0:
                return
            result.append({'kpi_code': code, 'title': title, 'text': text, 'impact': round(impact, 0),
                           'impact_fmt': fmt_money(impact, symbol, short=True), 'zone': snap['zone']})

        s = by_code.get('dias_cartera')
        if s and is_number(s['value']):
            goal = s['green']
            impact = (s['value'] - goal) / 365.0 * v['ventas_credito_12m']
            add('dias_cartera', _("Acelerar la cobranza"),
                _("Si bajas los días de cartera de %(a)s a %(b)s, liberas cerca de %(c)s de caja.",
                  a=round(s['value']), b=round(goal), c=fmt_money(impact, symbol, short=True)), impact)
        s = by_code.get('dias_inventario')
        if s and is_number(s['value']):
            goal = s['green']
            impact = (s['value'] - goal) / 365.0 * v['costo_ventas_12m']
            add('dias_inventario', _("Reducir el inventario"),
                _("Si bajas los días de inventario de %(a)s a %(b)s, liberas cerca de %(c)s de caja. "
                  "Revisa en Inventario y TRM los productos para vender o liquidar.",
                  a=round(s['value']), b=round(goal), c=fmt_money(impact, symbol, short=True)), impact)
        s = by_code.get('dias_proveedores')
        if s and is_number(s['value']):
            goal = s['green']
            impact = (goal - s['value']) / 365.0 * v['compras_12m']
            add('dias_proveedores', _("Negociar plazos con proveedores"),
                _("Si pasas de pagar a %(a)s días a %(b)s días, retienes cerca de %(c)s de caja.",
                  a=round(s['value']), b=round(goal), c=fmt_money(impact, symbol, short=True)), impact)
        for code, label in (('margen_bruto', _("margen bruto")), ('margen_operacional', _("margen operacional")),
                            ('margen_neto', _("margen neto"))):
            s = by_code.get(code)
            if s and is_number(s['value']):
                impact = (s['green'] - s['value']) / 100.0 * v['ventas_12m']
                add(code, _("Mejorar el %s", label),
                    _("Llevar el %(label)s de %(a)s %% a %(b)s %% significa cerca de %(c)s más de utilidad al año.",
                      label=label, a=round(s['value'], 1), b=round(s['green'], 1),
                      c=fmt_money(impact, symbol, short=True)), impact)
                break
        s = by_code.get('prueba_acida')
        if s and is_number(s['value']):
            impact = s['green'] * v['pasivo_corriente'] - (v['activo_corriente'] - v['inventarios'])
            add('prueba_acida', _("Reforzar la liquidez"),
                _("Para llegar a una prueba ácida de %(a)s hacen falta cerca de %(b)s en caja o cartera, "
                  "o reducir en esa cifra el pasivo de corto plazo (por ejemplo, pasar deuda a largo plazo).",
                  a=s['green'], b=fmt_money(impact, symbol, short=True)), impact)
        s = by_code.get('dias_caja')
        if s and is_number(s['value']):
            impact = (s['green'] - s['value']) * v['gasto_diario']
            add('dias_caja', _("Construir un colchón de caja"),
                _("Para cubrir %(a)s días de gasto hace falta cerca de %(b)s adicionales en caja.",
                  a=round(s['green']), b=fmt_money(impact, symbol, short=True)), impact)
        s = by_code.get('endeudamiento')
        if s and is_number(s['value']):
            impact = v['pasivo_total'] - s['green'] / 100.0 * v['activo_total']
            add('endeudamiento', _("Bajar el endeudamiento"),
                _("Para llegar a un endeudamiento de %(a)s %% habría que reducir el pasivo en cerca de %(b)s "
                  "o capitalizar la empresa.", a=round(s['green']), b=fmt_money(impact, symbol, short=True)), impact)
        result.sort(key=lambda r: (r['zone'] != 'riesgo', -r['impact']))
        return result[:6]

    # ── Data quality ────────────────────────────────────────────────────────

    @api.model
    def _data_quality(self, company, month):
        from .gf_tools import month_end
        warnings = []
        date_to = month_end(month)
        Move = self.env['account.move']
        drafts = Move.search_count([('company_id', '=', company.id), ('state', '=', 'draft'),
                                    ('date', '>=', month), ('date', '<=', date_to)])
        if drafts:
            warnings.append({'level': 'warning', 'code': 'drafts',
                             'message': _("Hay %(n)s documentos en borrador en %(m)s que no están en las cifras.",
                                          n=drafts, m=month_label_long(month))})
        unmapped = self.env['gf.cube.line'].search_count([('company_id', '=', company.id), ('rubro_id', '=', False)])
        if unmapped:
            warnings.append({'level': 'warning', 'code': 'unmapped',
                             'message': _("Hay cuentas con movimiento sin homologar a un rubro: revisa la homologación.")})
        lock = company.fiscalyear_lock_date
        if not lock or lock < date_to:
            warnings.append({'level': 'info', 'code': 'open_period',
                             'message': _("El período de %s no está cerrado: las cifras pueden cambiar.",
                                          month_label_long(month))})
        if 'account.bank.statement.line' in self.env:
            pending = self.env['account.bank.statement.line'].search_count(
                [('company_id', '=', company.id), ('is_reconciled', '=', False), ('date', '<=', date_to)])
            if pending:
                warnings.append({'level': 'info', 'code': 'bank',
                                 'message': _("Hay %s movimientos bancarios sin conciliar.", pending)})
        return warnings

    # ── Public API: dashboard ───────────────────────────────────────────────

    @api.model
    def get_dashboard(self, company_id=None, period=None, analytic_ids=None, sections=None):
        company = self._get_company(company_id)
        self = self.with_context(gf_cache={})
        today = fields.Date.context_today(self)
        month = parse_period(period, add_months(month_start(today), -1))
        analytic_ids = [int(a) for a in (analytic_ids or [])]
        data = self._load(company, analytic_ids)
        symbol = company.currency_id.symbol or '$'
        result = {
            'company': {'id': company.id, 'name': company.name, 'currency_symbol': symbol},
            'companies': [{'id': c.id, 'name': c.name} for c in self.env.companies],
            'period': month.strftime('%Y-%m'),
            'period_label': month_label_long(month),
            'analytic': bool(analytic_ids),
            'cube_last_build': fields.Datetime.to_string(company.gf_cube_last_build) if company.gf_cube_last_build else False,
            'expert': self.env.user.has_group('agente_financiero.group_gf_expert'),
            'categories': [{'code': c, 'name': n} for c, n in KPI_CATEGORIES
                           if c in ('liquidez', 'rentabilidad', 'endeudamiento', 'gestion', 'valoracion', 'riesgo')],
        }
        if not data.first_month:
            result.update({'empty': True, 'kpis': [], 'health': {'score': None, 'zone': 'sin_dato', 'categories': []},
                           'data_quality': [{'level': 'warning', 'code': 'empty',
                                             'message': _("No hay asientos publicados para analizar.")}]})
            return result
        budget_data = self._budget_data(company, month_range(add_months(month, -23), month), analytic_ids)
        kpis = self._kpis(company).filtered(lambda k: not k.bsc_perspective or k.category in
                                            ('liquidez', 'rentabilidad', 'endeudamiento', 'gestion', 'valoracion', 'riesgo'))
        snapshots = []
        for kpi in kpis:
            snap = self._kpi_snapshot(kpi, data, month, budget_data)
            snap['in_score'] = kpi.in_health_score
            snapshots.append(snap)
        v = self._variables(data, month)
        z = self._z_score(company, v)
        result['kpis'] = snapshots
        result['health'] = self._health(company, snapshots, z['zone'])
        result['recommendations'] = self._recommendations(company, snapshots, v)
        result['data_quality'] = self._data_quality(company, month)
        if data.analytic:
            pl = data.pl_month(month)
            result['data_quality'].insert(0, {'level': 'info', 'code': 'analytic', 'message': _(
                "Filtro analítico: solo se calculan los indicadores de resultados; los de balance no aplican.")})
            if pl['ventas'] and not pl['costo_ventas']:
                result['data_quality'].insert(0, {'level': 'warning', 'code': 'analytic_cost', 'message': _(
                    "El costo de ventas no está distribuido por cuenta analítica: los márgenes de esta línea no "
                    "descuentan el costo.")})
        result['alerts'] = [{'id': a.id, 'name': a.name, 'zone': a.zone, 'message': a.message,
                             'date': fields.Date.to_string(a.period)}
                            for a in self.env['gf.alert'].search([('company_id', '=', company.id),
                                                                  ('state', '=', 'new')], limit=8)]
        result['suggested_questions'] = self._suggested_questions(company, month, snapshots)
        result['glossary'] = {g.name.lower(): g.definition for g in self.env['gf.glossary'].search([])}
        sections = sections or ['results', 'diagnosis', 'cash', 'inventory', 'bsc']
        if 'results' in sections:
            result['waterfall'] = self._waterfall(data, add_months(month, -1), month)
            result['pl_table'] = self._pl_table(data, month, budget_data)
        if 'diagnosis' in sections and not data.analytic:
            result['dupont'] = self._dupont(data, month)
            result['zscore'] = self._zscore_history(data, month)
            result['eva'] = self._eva_history(data, month)
        if 'bsc' in sections:
            result['bsc'] = self._bsc(data, month)
        if 'cash' in sections and not data.analytic:
            result['cashflow'] = self._cashflow(company)
        if 'inventory' in sections and not data.analytic:
            result['inventory'] = self._inventory_dashboard(company)
        return result

    @api.model
    def _suggested_questions(self, company, month, snapshots):
        label = month_label_long(month).split(' de ')[0]
        questions = [_("¿Por qué cambió la utilidad neta de %s frente al mes anterior?", label)]
        by_code = {s['code']: s for s in snapshots}
        margin = by_code.get('margen_bruto')
        if margin and is_number(margin['value']) and is_number(margin['prev']) and margin['value'] < margin['prev']:
            questions.append(_("¿Por qué bajó el margen bruto en %s?", label))
        questions.append(_("¿Me alcanza la caja para las próximas 13 semanas?"))
        if month.month in (11, 12):
            questions.append(_("¿Alcanza la caja para la nómina y la prima de diciembre?"))
        risky = [s for s in snapshots if s['zone'] == 'riesgo']
        if risky:
            questions.append(_("¿Qué puedo hacer para mejorar %s?", risky[0]['name'].lower()))
        questions += [_("¿De dónde sale mi rentabilidad? Muéstrame el DuPont."),
                      _("¿Qué productos debo comprar o liquidar según la rotación y la TRM?"),
                      _("¿Qué pasa si subo precios 5 %?")]
        return questions[:6]

    @api.model
    def action_ask(self, prompt, company_id=None):
        """Open the chat with the agent, with the question already posted."""
        self._get_company(company_id)
        agent = self.env.ref('agente_financiero.ai_agent_agente_financiero', raise_if_not_found=False)
        if not agent or not agent.active:
            raise UserError(_("El agente Agente Financiero no está activo. Revise la configuración de IA."))
        channel = agent._create_ai_chat_channel()
        return {
            'type': 'ir.actions.client',
            'tag': 'agent_chat_action',
            'params': {'channelId': channel.id, 'user_prompt': prompt},
        }

    @api.model
    def get_kpi_detail(self, kpi_id, company_id=None, period=None, analytic_ids=None):
        company = self._get_company(company_id)
        self = self.with_context(gf_cache={})
        month = parse_period(period, month_start(fields.Date.context_today(self)))
        data = self._load(company, analytic_ids)
        kpi = self.env['gf.kpi'].browse(int(kpi_id))
        budget_data = self._budget_data(company, month_range(add_months(month, -23), month), analytic_ids)
        return self._kpi_snapshot(kpi, data, month, budget_data)

    @api.model
    def _fmt(self, company, value, unit='currency'):
        return fmt_value(value, unit, company.currency_id.symbol or '$')

    @api.model
    def _clean(self, value):
        """Round floats recursively for JSON answers."""
        if isinstance(value, float):
            return round(value, 2) if math.isfinite(value) else None
        if isinstance(value, dict):
            return {k: self._clean(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._clean(v) for v in value]
        return value
