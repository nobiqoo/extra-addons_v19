# -*- coding: utf-8 -*-
"""Planning tools of the engine: 13 week cash flow, 12 month projection, scenarios and inventory with TRM."""
import math
import statistics
from collections import defaultdict
from datetime import date, timedelta

from odoo import _, api, fields, models

from .gf_engine import GfData
from .gf_tools import (add_months, div, fmt_money, is_number, month_end, month_label, month_range, month_start)

CASH_CATEGORIES = [
    # code, label, direction, estimated
    ('cartera', 'Cobro de cartera', 1, False),
    ('pedidos_venta', 'Pedidos de venta por facturar', 1, False),
    ('ventas_proyectadas', 'Ventas proyectadas', 1, True),
    ('otros_ingresos', 'Otros ingresos programados', 1, False),
    ('proveedores', 'Pago a proveedores', -1, False),
    ('pedidos_compra', 'Pedidos de compra por facturar', -1, False),
    ('compras_proyectadas', 'Compras proyectadas', -1, True),
    ('gastos_generales', 'Gastos generales proyectados', -1, True),
    ('nomina', 'Nómina', -1, True),
    ('prestaciones', 'Prestaciones sociales', -1, False),
    ('impuestos', 'Impuestos', -1, False),
    ('creditos', 'Cuotas de créditos', -1, False),
    ('otros_egresos', 'Otros egresos programados', -1, False),
    ('inversion', 'Inversión evaluada', -1, False),
]
SCENARIO_KEYS = ('var_precio', 'var_volumen', 'var_costo', 'var_gastos', 'var_personal', 'trm', 'dias_cobro_extra',
                 'partner_id', 'partner_dias_extra')


class GfEnginePlanning(models.AbstractModel):
    _inherit = 'gf.engine'

    # ── Helpers ─────────────────────────────────────────────────────────────

    @api.model
    def _prefix_balance(self, company, prefixes, date_to=None):
        """Credit balance (credit − debit) of the accounts starting with the prefixes, from the cube."""
        if not prefixes:
            return 0.0
        accounts = self.env['account.account'].with_company(company).search(
            [('company_ids', 'in', company.id)]).filtered(lambda a: any((a.code or '').startswith(p) for p in prefixes))
        if not accounts:
            return 0.0
        domain = [('company_id', '=', company.id), ('account_id', 'in', accounts.ids)]
        if date_to:
            domain.append(('date', '<=', date_to))
        [(balance,)] = self.env['gf.cube.line']._read_group(domain, aggregates=['balance:sum'])
        return -(balance or 0.0)

    @api.model
    def _payment_delays(self, company, kind='receivable'):
        """Average days of delay against the due date per commercial partner, weighted by amount (12 months)."""
        account_type = 'asset_receivable' if kind == 'receivable' else 'liability_payable'
        line_field = 'debit_move_id' if kind == 'receivable' else 'credit_move_id'
        since = fields.Date.context_today(self) - timedelta(days=365)
        partials = self.env['account.partial.reconcile'].search_read(
            [('company_id', '=', company.id), ('max_date', '>=', since),
             (f'{line_field}.account_id.account_type', '=', account_type),
             (f'{line_field}.move_id.move_type', 'in', ('out_invoice', 'in_invoice'))],
            [line_field, 'amount', 'max_date'], limit=20000)
        if not partials:
            return {}, 0.0
        lines = self.env['account.move.line'].browse({p[line_field][0] for p in partials}).read(
            ['date_maturity', 'partner_id'])
        lines = {l['id']: l for l in lines}
        weighted, amounts = defaultdict(float), defaultdict(float)
        total_w = total_a = 0.0
        for p in partials:
            line = lines.get(p[line_field][0])
            if not line or not line['date_maturity']:
                continue
            delay = (p['max_date'] - line['date_maturity']).days
            partner = line['partner_id'][0] if line['partner_id'] else 0
            weighted[partner] += delay * p['amount']
            amounts[partner] += p['amount']
            total_w += delay * p['amount']
            total_a += p['amount']
        partners = self.env['res.partner'].browse([p for p in amounts if p])
        commercial = {p.id: p.commercial_partner_id.id for p in partners}
        result = defaultdict(lambda: [0.0, 0.0])
        for partner, amount in amounts.items():
            key = commercial.get(partner, partner)
            result[key][0] += weighted[partner]
            result[key][1] += amount
        delays = {k: max(-30.0, min(180.0, w / a)) for k, (w, a) in result.items() if a}
        default = max(-30.0, min(180.0, total_w / total_a)) if total_a else 0.0
        return delays, default

    @api.model
    def _term_days(self, partner, kind='customer'):
        term = partner.property_payment_term_id if kind == 'customer' else partner.property_supplier_payment_term_id
        if term and term.line_ids and 'nb_days' in term.line_ids._fields:
            return max(term.line_ids.mapped('nb_days') or [0])
        return 30

    # ── 13 week cash flow ───────────────────────────────────────────────────

    @api.model
    def _cashflow(self, company, scenario=None, extra_items=None, weeks=13):
        scenario = scenario or {}
        symbol = company.currency_id.symbol or '$'
        today = fields.Date.context_today(self)
        start = today - timedelta(days=today.weekday())
        week_starts = [start + timedelta(weeks=i) for i in range(weeks)]
        horizon = week_starts[-1] + timedelta(days=6)
        flows = defaultdict(lambda: defaultdict(float))
        doubtful = 0.0

        def add(category, when, amount):
            if amount and when <= horizon:
                index = max(0, (when - start).days // 7)
                flows[index][category] += amount

        data = self._load(company)
        v = self._variables(data, month_start(today))
        opening = v['caja']
        AML = self.env['account.move.line']
        delays, default_delay = self._payment_delays(company, 'receivable')
        extra_days = scenario.get('dias_cobro_extra') or 0
        partner_extra = (scenario.get('partner_id'), scenario.get('partner_dias_extra') or 0)
        receivables = AML.search_read(
            [('company_id', '=', company.id), ('parent_state', '=', 'posted'), ('reconciled', '=', False),
             ('account_id.account_type', '=', 'asset_receivable'), ('amount_residual', '!=', 0)],
            ['amount_residual', 'date_maturity', 'date', 'partner_id'], limit=50000)
        partner_ids = {r['partner_id'][0] for r in receivables if r['partner_id']}
        commercial = {p.id: p.commercial_partner_id.id for p in self.env['res.partner'].browse(partner_ids)}
        for line in receivables:
            # Rounding residues of partial payments are not collectible cash
            if abs(line['amount_residual']) < 1:
                continue
            due = line['date_maturity'] or line['date']
            partner = commercial.get(line['partner_id'][0]) if line['partner_id'] else 0
            if (today - due).days > (company.gf_uncollectible_days or 180):
                doubtful += line['amount_residual']
                continue
            delay = delays.get(partner, default_delay) + extra_days
            if partner_extra[0] and partner == partner_extra[0]:
                delay += partner_extra[1]
            add('cartera', due + timedelta(days=round(delay)), line['amount_residual'])
        payables = AML.search_read(
            [('company_id', '=', company.id), ('parent_state', '=', 'posted'), ('reconciled', '=', False),
             ('account_id.account_type', '=', 'liability_payable'), ('amount_residual', '!=', 0)],
            ['amount_residual', 'date_maturity', 'date'], limit=50000)
        for line in payables:
            add('proveedores', line['date_maturity'] or line['date'], line['amount_residual'])
        # Confirmed orders not yet invoiced
        so_by_week = defaultdict(float)
        if 'sale.order' in self.env:
            orders = self.env['sale.order'].search([('company_id', '=', company.id), ('state', '=', 'sale'),
                                                     ('invoice_status', 'in', ('to invoice', 'no'))], limit=2000)
            for order in orders:
                amount = order.amount_to_invoice
                if amount <= 0:
                    continue
                base = (order.commitment_date or order.date_order).date() + timedelta(days=7)
                partner = order.partner_id.commercial_partner_id
                when = base + timedelta(days=self._term_days(partner) + round(delays.get(partner.id, default_delay)))
                add('pedidos_venta', when, amount)
                so_by_week[max(0, (when - start).days // 7)] += amount
        po_by_week = defaultdict(float)
        if 'purchase.order' in self.env:
            orders = self.env['purchase.order'].search([('company_id', '=', company.id), ('state', '=', 'purchase'),
                                                         ('invoice_status', 'in', ('to invoice', 'no'))], limit=2000)
            for order in orders:
                amount = 0.0
                for line in order.order_line.filtered(lambda l: not l.display_type):
                    pending = line.product_qty - line.qty_invoiced
                    if pending > 0 and line.product_qty:
                        amount += line.price_total * pending / line.product_qty
                if amount <= 0:
                    continue
                amount = order.currency_id._convert(amount, company.currency_id, company, today)
                base = (order.date_planned or order.date_order).date()
                when = base + timedelta(days=self._term_days(order.partner_id.commercial_partner_id, 'supplier'))
                add('pedidos_compra', when, -amount)
                po_by_week[max(0, (when - start).days // 7)] += amount
        # Projected activity beyond the collection and payment horizons
        dso = div(v['cartera_promedio'], v['ventas_credito_12m'])
        dso = dso * 365 if dso else 30
        dpo = div(v['proveedores_promedio'], v['compras_12m'])
        dpo = dpo * 365 if dpo else 30
        price, volume = 1 + (scenario.get('var_precio') or 0) / 100.0, 1 + (scenario.get('var_volumen') or 0) / 100.0
        cost = 1 + (scenario.get('var_costo') or 0) / 100.0
        trm_factor = self._trm_cost_factor(company, scenario.get('trm'))
        monthly_sales = v['ventas_3m'] / 3.0 * price * volume
        monthly_costs = v['costo_ventas_3m'] / 3.0 * volume * cost * trm_factor
        general = (v['gastos_operacionales_3m'] - v['gastos_personal_3m'] - v['depreciacion_3m']) / 3.0
        general *= 1 + (scenario.get('var_gastos') or 0) / 100.0
        vat = 1.19 if company.country_code == 'CO' else 1.0
        for i, week in enumerate(week_starts):
            if (week - today).days >= dso:
                add('ventas_proyectadas', week, max(0.0, monthly_sales * vat * 7 / 30.0 - so_by_week.get(i, 0.0)))
            if (week - today).days >= dpo:
                add('compras_proyectadas', week, -max(0.0, monthly_costs * vat * 7 / 30.0 - po_by_week.get(i, 0.0)))
            if (week - today).days >= 30:
                add('gastos_generales', week, -general * 7 / 30.0)
        # Payroll and social benefits
        payroll = v['gastos_personal_3m'] / 3.0 * (company.gf_payroll_cash_factor or 0.0) / 100.0
        payroll *= 1 + (scenario.get('var_personal') or 0) / 100.0
        month = month_start(today)
        while month <= horizon:
            end = month_end(month)
            if company.gf_payroll_frequency == 'biweekly':
                mid = date(month.year, month.month, 15)
                if mid >= today:
                    add('nomina', mid, -payroll / 2)
                if end >= today:
                    add('nomina', end, -payroll / 2)
            elif end >= today:
                add('nomina', end, -payroll)
            month = add_months(month, 1)
        for when, prefixes, label in self._benefit_dates(today, horizon):
            add('prestaciones', when, -self._prefix_balance(company, prefixes))
        # Scheduled items (taxes, loans, others)
        for item in self.env['gf.cash.schedule'].search([('company_id', '=', company.id)]):
            for when, amount in item._occurrences(today, horizon):
                category = {'tax': 'impuestos', 'loan': 'creditos'}.get(item.item_type) or \
                    ('otros_ingresos' if amount > 0 else 'otros_egresos')
                add(category, when, amount)
        for when, amount in (extra_items or []):
            add('inversion', when, amount)
        # Weekly table
        rows, balance = [], opening
        min_cash = company.gf_min_cash or 0.0
        for i, week in enumerate(week_starts):
            inflows = sum(a for c, a in flows[i].items() if a > 0)
            outflows = sum(a for c, a in flows[i].items() if a < 0)
            closing = balance + inflows + outflows
            rows.append({
                'label': _("Sem %(n)s · %(d)s", n=i + 1, d=week.strftime('%d/%m')), 'start': fields.Date.to_string(week),
                'opening': round(balance, 2), 'inflows': round(inflows, 2), 'outflows': round(outflows, 2),
                'closing': round(closing, 2), 'below_min': closing < min_cash,
                'detail': {c: round(flows[i].get(c, 0.0), 2) for c, _l, _d, _e in CASH_CATEGORIES},
            })
            balance = closing
        lowest = min(rows, key=lambda r: r['closing'])
        first_below = next((r for r in rows if r['below_min']), None)
        return {
            'opening': round(opening, 2), 'opening_fmt': fmt_money(opening, symbol),
            'min_cash': min_cash, 'min_cash_fmt': fmt_money(min_cash, symbol),
            'weeks': rows,
            'categories': [{'code': c, 'name': l, 'direction': d, 'estimated': e} for c, l, d, e in CASH_CATEGORIES],
            'totals': {c: round(sum(r['detail'][c] for r in rows), 2) for c, _l, _d, _e in CASH_CATEGORIES},
            'lowest': {'label': lowest['label'], 'closing': lowest['closing'],
                       'closing_fmt': fmt_money(lowest['closing'], symbol)},
            'first_below_min': first_below and first_below['label'],
            'closing_fmt': fmt_money(rows[-1]['closing'], symbol),
            'doubtful': round(doubtful, 2), 'doubtful_fmt': fmt_money(doubtful, symbol),
            'dso': round(dso), 'dpo': round(dpo),
            'note': _("Cartera ajustada por el comportamiento real de pago de cada cliente (últimos 12 meses). "
                      "Las líneas proyectadas son estimadas con el promedio de los últimos 3 meses."),
        }

    @api.model
    def _benefit_dates(self, today, horizon):
        """Colombian payment dates of social benefits within the horizon, with their liability prefixes."""
        result = []
        for year in (today.year, today.year + 1):
            for when, prefixes, label in (
                    (date(year, 1, 31), ['2515'], _("Intereses sobre cesantías")),
                    (date(year, 2, 14), ['2510'], _("Cesantías")),
                    (date(year, 6, 30), ['2520'], _("Prima de servicios (junio)")),
                    (date(year, 12, 20), ['2520'], _("Prima de servicios (diciembre)"))):
                if today <= when <= horizon:
                    result.append((when, prefixes, label))
        return result

    # ── TRM ─────────────────────────────────────────────────────────────────

    @api.model
    def _usd(self):
        return self.env.ref('base.USD', raise_if_not_found=False)

    @api.model
    def _trm_info(self, company, currency=None):
        currency = currency or self._usd()
        if not currency or currency == company.currency_id:
            return None
        today = fields.Date.context_today(self)
        trm = currency._convert(1.0, company.currency_id, company, today, round=False)
        rates = self.env['res.currency.rate'].search(
            [('currency_id', '=', currency.id), ('company_id', 'in', [company.id, False]),
             ('name', '>=', today - timedelta(days=365)), ('name', '<=', today)], order='name asc')
        history = [(r.name, r.inverse_company_rate) for r in rates if r.inverse_company_rate]
        last90 = [value for day, value in history if day >= today - timedelta(days=90)]
        return {
            'currency': currency.name, 'trm': trm,
            'avg90': sum(last90) / len(last90) if last90 else trm,
            'budget': company.gf_budget_trm or None, 'history': history,
        }

    @api.model
    def _trm_cost_factor(self, company, new_trm):
        if not new_trm:
            return 1.0
        info = self._trm_info(company)
        if not info or not info['trm']:
            return 1.0
        share = (company.gf_import_cost_share or 0.0) / 100.0
        return 1 + share * (new_trm / info['trm'] - 1)

    # ── 12 month projection and scenarios ───────────────────────────────────

    @api.model
    def _projection(self, company, scenario=None, months=12):
        scenario = scenario or {}
        data = self._load(company)
        today = fields.Date.context_today(self)
        current = month_start(today)
        last_closed = add_months(current, -1)
        future = month_range(add_months(current, 1), add_months(current, months))
        budget = self.env['gf.budget']._budget_amounts(company, future)
        recent = month_range(add_months(last_closed, -2), last_closed)
        overrides = {}
        tax = (company.gf_tax_rate or 0.0) / 100.0
        price, volume = 1 + (scenario.get('var_precio') or 0) / 100.0, 1 + (scenario.get('var_volumen') or 0) / 100.0
        cost = (1 + (scenario.get('var_costo') or 0) / 100.0) * self._trm_cost_factor(company, scenario.get('trm'))
        expenses = 1 + (scenario.get('var_gastos') or 0) / 100.0
        personal = 1 + (scenario.get('var_personal') or 0) / 100.0
        pl_rubros = [r for r in data.rubros.values() if r.statement == 'pl']
        growth = {}
        for rubro in pl_rubros:
            now = sum(data.movement(m, rubro.code) for m in recent)
            before = sum(data.movement(add_months(m, -12), rubro.code) for m in recent)
            growth[rubro.code] = max(-0.5, min(0.5, now / before - 1)) if before and now and (now / before) > 0 else 0.0
        base_overrides, scen_overrides = {}, {}
        for m in future:
            base, scen = {}, {}
            for rubro in pl_rubros:
                code = rubro.code
                if code in budget.get(m, {}):
                    value = budget[m][code]
                else:
                    ly = data.movement(add_months(m, -12), code)
                    value = ly * (1 + growth[code]) if ly else sum(data.movement(x, code) for x in recent) / 3.0
                base[code] = value
                factor = 1.0
                if rubro.group == 'ingreso_operacional':
                    factor = price * volume
                elif rubro.group == 'costo':
                    factor = volume * cost
                elif code == 'GASTO_PERSONAL':
                    factor = personal
                elif rubro.group == 'gasto_operacional' and code != 'DEPRECIACION':
                    factor = expenses
                scen[code] = value * factor
            base_overrides[m], scen_overrides[m] = base, scen
        result = {}
        for key, overrides in (('base', base_overrides), ('escenario', scen_overrides)):
            projected = GfData(company, data.rubros, data.mov, data.first_month, max(future), data.analytic)
            projected.overrides = overrides
            # Income tax as a monthly provision on the projected profit
            for m in future:
                pl = projected.pl_month(m)
                uai = pl['utilidad_antes_impuestos']
                for rubro in pl_rubros:
                    if rubro.group == 'impuesto':
                        overrides[m][rubro.code] = 0.0
                tax_code = next((r.code for r in pl_rubros if r.group == 'impuesto'), None)
                if tax_code:
                    overrides[m][tax_code] = max(0.0, uai) * tax
                projected._pl.clear()
            rows = {var: [round(projected.pl_month(m)[var], 2) for m in future]
                    for var in ('ventas', 'costo_ventas', 'utilidad_bruta', 'gastos_operacionales',
                                'utilidad_operacional', 'ebitda', 'utilidad_antes_impuestos', 'impuesto_renta',
                                'utilidad_neta')}
            result[key] = {'rows': rows, 'totals': {k: round(sum(vals), 2) for k, vals in rows.items()}}
        symbol = company.currency_id.symbol or '$'
        diff = {k: round(result['escenario']['totals'][k] - result['base']['totals'][k], 2) for k in result['base']['totals']}
        return {
            'labels': [month_label(m) for m in future], 'base': result['base'], 'escenario': result['escenario'],
            'diferencia': diff, 'diferencia_fmt': {k: fmt_money(x, symbol) for k, x in diff.items()},
            'totales_fmt': {key: {k: fmt_money(x, symbol) for k, x in result[key]['totals'].items()}
                            for key in ('base', 'escenario')},
            'metodo': _("Cada mes sale del presupuesto vigente si existe; si no, del mismo mes del año anterior con el "
                        "crecimiento de los últimos 3 meses, o del promedio de los últimos 3 meses."),
        }

    @api.model
    def _scenario_compare(self, company, params):
        params = {k: params.get(k) for k in SCENARIO_KEYS if params.get(k) not in (None, False, '')}
        symbol = company.currency_id.symbol or '$'
        projection = self._projection(company, params)
        cash_base = self._cashflow(company)
        cash_scen = self._cashflow(company, params)
        return {
            'parametros': params,
            'proyeccion': projection,
            'caja': {
                'base_minimo': cash_base['lowest']['closing'], 'escenario_minimo': cash_scen['lowest']['closing'],
                'base_final': cash_base['weeks'][-1]['closing'], 'escenario_final': cash_scen['weeks'][-1]['closing'],
                'base_minimo_fmt': fmt_money(cash_base['lowest']['closing'], symbol),
                'escenario_minimo_fmt': fmt_money(cash_scen['lowest']['closing'], symbol),
                'base_final_fmt': fmt_money(cash_base['weeks'][-1]['closing'], symbol),
                'escenario_final_fmt': fmt_money(cash_scen['weeks'][-1]['closing'], symbol),
                'semanas_bajo_minimo_escenario': [w['label'] for w in cash_scen['weeks'] if w['below_min']],
                'series_base': [w['closing'] for w in cash_base['weeks']],
                'series_escenario': [w['closing'] for w in cash_scen['weeks']],
                'labels': [w['label'] for w in cash_base['weeks']],
            },
        }

    # ── Inventory and TRM ───────────────────────────────────────────────────

    @api.model
    def _inventory_rows(self, company):
        """One row per storable product: stock, demand, ABC-XYZ, coverage, reorder point,
        replacement cost with the TRM and the suggested signal."""
        if 'stock.quant' not in self.env:
            return []
        today = fields.Date.context_today(self)
        since = today - timedelta(days=365)
        Product = self.env['product.product'].with_company(company)
        quants = self.env['stock.quant'].sudo()._read_group(
            [('company_id', '=', company.id), ('location_id.usage', '=', 'internal')],
            groupby=['product_id', 'location_id'], aggregates=['quantity:sum'])
        qty = defaultdict(float)
        qty_wh = defaultdict(lambda: defaultdict(float))
        for product, location, quantity in quants:
            qty[product.id] += quantity
            warehouse = location.warehouse_id.name or location.display_name
            qty_wh[product.id][warehouse] += quantity
        Move = self.env['stock.move'].sudo()
        out_domain = [('company_id', '=', company.id), ('state', '=', 'done'), ('date', '>=', since),
                      ('location_id.usage', '=', 'internal'), ('location_dest_id.usage', 'in', ('customer', 'production'))]
        ret_domain = [('company_id', '=', company.id), ('state', '=', 'done'), ('date', '>=', since),
                      ('location_id.usage', '=', 'customer'), ('location_dest_id.usage', '=', 'internal')]
        monthly = defaultdict(lambda: defaultdict(float))
        for product, month, quantity in Move._read_group(out_domain, groupby=['product_id', 'date:month'],
                                                         aggregates=['product_qty:sum']):
            monthly[product.id][month_start(month)] += quantity
        for product, month, quantity in Move._read_group(ret_domain, groupby=['product_id', 'date:month'],
                                                         aggregates=['product_qty:sum']):
            monthly[product.id][month_start(month)] -= quantity
        last90 = defaultdict(float)
        for product, quantity in Move._read_group(out_domain + [('date', '>=', today - timedelta(days=90))],
                                                  groupby=['product_id'], aggregates=['product_qty:sum']):
            last90[product.id] += quantity
        out_wh = defaultdict(lambda: defaultdict(float))
        for product, location, quantity in Move._read_group(out_domain + [('date', '>=', today - timedelta(days=90))],
                                                            groupby=['product_id', 'location_id'],
                                                            aggregates=['product_qty:sum']):
            out_wh[product.id][location.warehouse_id.name or location.display_name] += quantity
        last_move = {p.id: d for p, d in Move._read_group(
            [('company_id', '=', company.id), ('state', '=', 'done')], groupby=['product_id'], aggregates=['date:max'])}
        product_ids = set(qty) | set(monthly)
        products = Product.browse(product_ids).filtered(lambda p: p.is_storable)
        sales = self._sales_by_product(company, self._load(company), since, today)
        months12 = month_range(add_months(today, -11), today)
        trm = self._trm_info(company)
        rows = []
        for product in products:
            on_hand = qty.get(product.id, 0.0)
            series = [monthly[product.id].get(m, 0.0) for m in months12]
            consumption = sum(series)
            daily = last90.get(product.id, 0.0) / 90.0 or consumption / 365.0
            cost = product.standard_price
            value = on_hand * cost
            mean = consumption / 12.0
            cv = statistics.pstdev(series) / mean if mean > 0 else None
            sigma_daily = statistics.pstdev(series) / math.sqrt(30) if mean > 0 else 0.0
            seller = product.seller_ids.filtered(
                lambda s: (not s.company_id or s.company_id == company)
                and (not s.product_id or s.product_id == product))[:1]
            lead = seller.delay if seller else (getattr(product, 'produce_delay', 0) or 15)
            safety = (company.gf_service_level_z or 0.0) * sigma_daily * math.sqrt(max(lead, 1))
            reorder = daily * lead + safety
            incoming = product.with_context(company_id=company.id).incoming_qty
            suggested = max(0.0, reorder + daily * (company.gf_review_days or 0) - on_hand - incoming)
            coverage = on_hand / daily if daily > 0 else None
            rotation = consumption / on_hand if on_hand > 0 else None
            replacement = cost
            foreign_price = None
            foreign = False
            if seller:
                foreign = seller.currency_id and seller.currency_id != company.currency_id
                foreign_price = seller.price
                replacement = seller.currency_id._convert(seller.price, company.currency_id, company, today) \
                    if foreign else seller.price
                if foreign:
                    replacement *= 1 + (company.gf_landed_cost_pct or 0.0) / 100.0
            sale_price = product.lst_price
            last = last_move.get(product.id)
            idle_days = (today - last.date()).days if last else None
            rows.append({
                'product_id': product.id, 'qty': on_hand, 'value': value, 'cost': cost, 'daily': daily,
                'consumption': consumption, 'sales_value': sales.get(product, [0.0, 0.0])[0] or consumption * cost,
                'cv': cv, 'lead': lead, 'safety': safety, 'reorder': reorder, 'incoming': incoming,
                'suggested': suggested, 'coverage': coverage, 'rotation': rotation,
                'days_inventory': 365.0 / rotation if rotation else None, 'idle_days': idle_days,
                'foreign': bool(foreign), 'foreign_price': foreign_price,
                'foreign_currency': seller.currency_id.name if seller else False,
                'replacement': replacement, 'sale_price': sale_price,
                'margin_current': div(sale_price - cost, sale_price) * 100 if sale_price else None,
                'margin_replacement': div(sale_price - replacement, sale_price) * 100 if sale_price else None,
                'warehouses': {wh: [round(q, 2), round(out_wh[product.id].get(wh, 0.0) / 90.0, 4)]
                               for wh, q in qty_wh[product.id].items()},
            })
        # ABC by sales value, XYZ by stability of the demand
        total = sum(max(r['sales_value'], 0.0) for r in rows)
        cumulative = 0.0
        for row in sorted(rows, key=lambda r: -r['sales_value']):
            cumulative += max(row['sales_value'], 0.0)
            share = cumulative / total if total else 1.0
            row['abc'] = 'A' if share <= 0.8 else ('B' if share <= 0.95 else 'C')
            cv = row['cv']
            row['xyz'] = 'Z' if cv is None or cv > 1.0 else ('Y' if cv > 0.5 else 'X')
            row.update(self._inventory_signal(company, row, trm))
        return rows

    @api.model
    def _inventory_signal(self, company, row, trm):
        target = company.gf_target_margin or 0.0
        coverage, lead = row['coverage'], row['lead']
        reasons = []
        low_coverage = coverage is not None and coverage < lead + (company.gf_review_days or 0) / 2.0 and row['daily'] > 0
        if row['qty'] <= 0 and row['daily'] > 0:
            low_coverage = True
        if low_coverage:
            if row['foreign'] and trm:
                reference = min(x for x in (trm['avg90'], trm['budget']) if x) if (trm['avg90'] or trm['budget']) else trm['trm']
                if trm['trm'] <= reference:
                    return {'signal': 'comprar_ya', 'reason': _(
                        "Cobertura de %(c)s días, menor que el tiempo de entrega (%(l)s días), y la TRM de hoy "
                        "(%(t)s) está por debajo de su promedio de 90 días o de la presupuestada (%(r)s).",
                        c=round(coverage or 0), l=lead, t=round(trm['trm'], 2), r=round(reference, 2))}
                return {'signal': 'comprar_justo', 'reason': _(
                    "Cobertura de %(c)s días, menor que el tiempo de entrega (%(l)s días), pero la TRM de hoy (%(t)s) "
                    "está por encima de su promedio de 90 días (%(a)s): compra solo hasta el punto de reorden.",
                    c=round(coverage or 0), l=lead, t=round(trm['trm'], 2), a=round(trm['avg90'], 2))}
            return {'signal': 'comprar_ya', 'reason': _(
                "Cobertura de %(c)s días, menor que el tiempo de entrega de %(l)s días.", c=round(coverage or 0), l=lead)}
        if is_number(row['margin_replacement']) and row['sale_price'] and row['margin_replacement'] < target:
            return {'signal': 'subir_precio', 'reason': _(
                "Con el costo de reposición (%(r)s) el margen queda en %(m)s %%, por debajo del objetivo de %(t)s %%.",
                r=round(row['replacement']), m=round(row['margin_replacement'], 1), t=round(target, 1))}
        slow = row['idle_days'] is not None and row['idle_days'] > (company.gf_slow_moving_days or 0)
        high = coverage is not None and coverage > (company.gf_high_coverage_days or 0)
        if row['qty'] > 0 and (slow or high or (row['daily'] == 0 and row['qty'] > 0)):
            if slow or row['daily'] == 0:
                reasons.append(_("sin movimiento hace %s días", row['idle_days'] or '—'))
            if high:
                reasons.append(_("cobertura de %s días", round(coverage)))
            if row['foreign'] and row['replacement'] < row['cost']:
                reasons.append(_("reponerlo hoy cuesta menos que el costo en inventario"))
            return {'signal': 'vender', 'reason': _("Conviene vender o liquidar: %s.", ', '.join(reasons))}
        return {'signal': 'mantener', 'reason': _("Cobertura y margen dentro de lo esperado.")}

    @api.model
    def _inventory_dashboard(self, company):
        Line = self.env['gf.inventory.line']
        if 'stock.quant' not in self.env:
            return {'available': False}
        lines = Line.search([('company_id', '=', company.id)])
        if not lines:
            Line._refresh(company)
            lines = Line.search([('company_id', '=', company.id)])
        symbol = company.currency_id.symbol or '$'
        matrix = []
        for abc in 'ABC':
            for xyz in 'XYZ':
                subset = lines.filtered(lambda l: l.abc == abc and l.xyz == xyz)
                matrix.append([xyz, abc, len(subset), round(sum(subset.mapped('value')), 2)])
        signals = []
        for code, name in Line._fields['signal'].selection:
            subset = lines.filtered(lambda l: l.signal == code)
            signals.append({'code': code, 'name': name, 'count': len(subset), 'value': round(sum(subset.mapped('value')), 2),
                            'value_fmt': fmt_money(sum(subset.mapped('value')), symbol, short=True)})
        top = lines.sorted('value', reverse=True)[:15]
        warehouses = sorted({wh for l in top for wh in (l.warehouse_data or {})})
        heat = []
        for y, line in enumerate(top):
            for x, wh in enumerate(warehouses):
                qty, daily = (line.warehouse_data or {}).get(wh, [0, 0])
                days = round(qty / daily) if daily else (999 if qty else None)
                if days is not None:
                    heat.append([x, y, min(days, 999)])
        trm = self._trm_info(company)
        trm_data = None
        if trm:
            imported = lines.filtered('foreign')
            usd_basket = sum(l.qty * (l.foreign_price or 0.0) for l in imported)
            book = sum(imported.mapped('value'))
            landed = 1 + (company.gf_landed_cost_pct or 0.0) / 100.0
            history = trm['history'][-120:]
            trm_data = {
                'currency': trm['currency'], 'trm': round(trm['trm'], 2), 'avg90': round(trm['avg90'], 2),
                'budget': trm['budget'], 'labels': [fields.Date.to_string(d) for d, _v in history],
                'values': [round(v, 2) for _d, v in history],
                'replacement': [round(usd_basket * v * landed, 2) for _d, v in history],
                'book_value': round(book, 2),
            }
        return {
            'available': True, 'last_refresh': fields.Datetime.to_string(lines[:1].create_date) if lines else False,
            'abc_xyz': matrix, 'signals': signals,
            'heatmap': {'products': [l.product_id.display_name for l in top], 'warehouses': warehouses, 'values': heat},
            'trm': trm_data,
            'total_value_fmt': fmt_money(sum(lines.mapped('value')), symbol, short=True),
            'slow_value_fmt': fmt_money(sum(lines.filtered(lambda l: l.signal == 'vender').mapped('value')), symbol, short=True),
        }
