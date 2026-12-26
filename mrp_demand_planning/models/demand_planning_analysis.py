# -*- coding: utf-8 -*-
"""
Data of the advanced analysis screen: the statistics are computed here, in Python, and
the screen only draws them. Every block says how it was computed so the charts can be
explained to a planner.
"""
import math
import random
import statistics
from collections import defaultdict
from statistics import NormalDist

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models

from ..tools import forecast_engine

NORMAL = NormalDist()


def _histogram(values, bins=None):
    """Bins (center, count, start, end) with the square-root rule, between 5 and 12 bins."""
    if not values:
        return [], 0.0
    low, high = min(values), max(values)
    if high == low:
        return [{'x': low, 'count': len(values), 'start': low, 'end': high}], 1.0
    bins = bins or min(max(int(math.ceil(math.sqrt(len(values)))), 5), 12)
    width = (high - low) / bins
    counts = [0] * bins
    for value in values:
        counts[min(int((value - low) / width), bins - 1)] += 1
    return [{'x': low + (i + 0.5) * width, 'count': c, 'start': low + i * width, 'end': low + (i + 1) * width}
            for i, c in enumerate(counts)], width


def _normal_curve(mean, std, scale=1.0, points=81, sigmas=4.0, floor=None):
    """Points of the normal density, scaled (counts per bin when scale = n · bin width)."""
    if std <= 0:
        return []
    start = mean - sigmas * std
    if floor is not None:
        start = max(start, floor)
    end = mean + sigmas * std
    step = (end - start) / (points - 1)
    dist = NormalDist(mean, std)
    return [{'x': round(start + i * step, 4), 'y': round(dist.pdf(start + i * step) * scale, 6)} for i in range(points)]


def _moments(values):
    n = len(values)
    if n < 3:
        return {}
    mean = statistics.mean(values)
    std = statistics.pstdev(values)
    if not std:
        return {'n': n, 'mean': mean, 'std': 0.0}
    skew = sum(((v - mean) / std) ** 3 for v in values) / n
    kurt = sum(((v - mean) / std) ** 4 for v in values) / n - 3
    jarque_bera = n / 6 * (skew ** 2 + kurt ** 2 / 4)
    within = lambda k: sum(1 for v in values if abs(v - mean) <= k * std) / n * 100
    return {
        'n': n, 'mean': mean, 'std': std, 'cv': std / mean if mean else 0.0,
        'skew': skew, 'kurtosis': kurt, 'jarque_bera': jarque_bera,
        # χ² with 2 degrees of freedom: p = e^(-JB/2)
        'normal_p': math.exp(-jarque_bera / 2),
        'within_1': within(1), 'within_2': within(2), 'within_3': within(3),
        'median': statistics.median(values), 'min': min(values), 'max': max(values),
    }


class DemandPlanningItem(models.Model):
    _inherit = 'demand.planning.item'

    def action_open_analysis(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.client',
            'tag': 'mrp_demand_planning.analysis',
            'name': _('Análisis avanzado'),
            'context': {'active_id': self.id},
        }

    @api.model
    def get_analysis_items(self):
        items = self.search([('last_run_id', '!=', False), ('company_id', 'in', self.env.companies.ids)])
        return [{'id': i.id, 'name': '%s · %s' % (i.product_id.display_name, i.warehouse_id.code),
                 'abc': i.abc_class, 'health': i.health_state} for i in items.sorted(
                     lambda i: (i.abc_class or 'Z', i.product_id.display_name))]

    def get_analysis_data(self):
        self.ensure_one()
        item = self.with_company(self.company_id)
        profile = item.profile_id
        histories = item.history_ids.sorted('date')
        first = next((i for i, h in enumerate(histories) if h.qty_clean or h.qty_raw), len(histories))
        histories = histories[first:]
        base = [h.qty_clean for h in histories if not h.is_outlier]
        d, sigma = item.demand_mean, item.demand_std
        period_days = profile.period_days if profile else 30.4
        lines = item.forecast_ids.filtered(lambda f: f.run_id == item.last_run_id).sorted('date')
        return {
            'item': self._analysis_header(item),
            'timeline': self._analysis_timeline(item, histories, lines),
            'control': self._analysis_control(histories, d, sigma),
            'gauss': self._analysis_gauss(base, d, sigma),
            'lead_demand': self._analysis_lead_demand(item, d, sigma, period_days),
            'leadtime': self._analysis_leadtime(item),
            'backtest': self._analysis_backtest(item, histories),
            'seasonality': self._analysis_seasonality(histories, profile),
            'decomposition': self._analysis_decomposition(histories, profile),
            'ranking': [{'label': r['label'], 'wape': round(r['wape'], 2), 'mape': round(r['mape'], 2),
                         'bias': round(r['bias'], 2), 'chosen': r['code'] == item.method_used}
                        for r in (item.ranking or [])],
            'montecarlo': self._analysis_montecarlo(item, lines, sigma, period_days),
        }

    def _analysis_header(self, item):
        z = forecast_engine.service_z(item.profile_id.service_level) if item.profile_id else 0.0
        return {
            'id': item.id, 'name': item.product_id.display_name, 'warehouse': item.warehouse_id.name,
            'uom': item.uom_id.name, 'profile': item.profile_id.complete_name, 'abc': item.abc_class,
            'xyz': item.xyz_class, 'pattern': dict(forecast_engine.PATTERNS).get(item.pattern, ''),
            'method': dict(forecast_engine.method_selection()).get(item.method_used, ''),
            'method_reason': item.method_reason, 'demand_mean': item.demand_mean, 'demand_std': item.demand_std,
            'cv': item.demand_std / item.demand_mean if item.demand_mean else 0.0,
            'lt_used': item.lt_used, 'lt_std': item.lt_real_std, 'safety_stock': item.safety_stock,
            'reorder_point': item.reorder_point, 'min_qty': item.min_qty, 'max_qty': item.max_qty,
            'service_level': item.profile_id.service_level, 'z': z, 'qty_available': item.qty_available,
            'period': dict(item.profile_id._fields['period'].selection).get(item.profile_id.period, ''),
            'planning_mode': item.profile_id.planning_mode,
        }

    def _analysis_timeline(self, item, histories, lines):
        return {
            'history': [{'date': str(h.date), 'raw': h.qty_raw, 'clean': h.qty_clean, 'outlier': h.is_outlier,
                         'lost': h.qty_lost} for h in histories],
            'forecast': [{'date': str(f.date), 'plan': f.qty_final, 'statistical': f.qty_statistical,
                          'low': f.qty_low, 'high': f.qty_high} for f in lines],
            'interval': item.profile_id.interval_level,
        }

    def _analysis_control(self, histories, d, sigma):
        """Shewhart individuals chart on the clean demand."""
        points = [{'date': str(h.date), 'value': h.qty_clean, 'raw': h.qty_raw, 'outlier': h.is_outlier}
                  for h in histories]
        limits = {'center': d, 'ucl': d + 3 * sigma, 'lcl': max(d - 3 * sigma, 0.0),
                  'uwl': d + 2 * sigma, 'lwl': max(d - 2 * sigma, 0.0)}
        beyond = [p for p in points if p['raw'] > limits['ucl'] or p['raw'] < limits['lcl']]
        # Western Electric rule 2: 8 points in a row on the same side of the center line
        run, side, runs = 0, 0, 0
        for p in points:
            current = 1 if p['value'] > d else -1 if p['value'] < d else 0
            run = run + 1 if current and current == side else (1 if current else 0)
            side = current
            if run == 8:
                runs += 1
        return dict(limits, points=points, beyond=len(beyond), runs=runs)

    def _analysis_gauss(self, base, d, sigma):
        bins, width = _histogram(base)
        moments = _moments(base)
        return {
            'bins': bins, 'curve': _normal_curve(d, sigma, len(base) * width if width else 1.0, floor=None),
            'mean': d, 'std': sigma, 'moments': moments,
            'theoretical': {'within_1': 68.27, 'within_2': 95.45, 'within_3': 99.73},
        }

    def _analysis_lead_demand(self, item, d, sigma, period_days):
        """Demand during the lead time ~ N(d·LT, √(LT·σd² + d²·σLT²)): the safety stock is the
        distance from its mean to the reorder point."""
        lt = item.lt_used / period_days
        sigma_lt = item.lt_real_std / period_days
        mean = d * lt
        std = math.sqrt(max(lt * sigma ** 2 + d ** 2 * sigma_lt ** 2, 0.0))
        rop = mean + item.safety_stock
        if std <= 0:
            return {'mean': mean, 'std': 0.0, 'rop': rop, 'curve': []}
        z = (rop - mean) / std
        service = NORMAL.cdf(z)
        # Expected units short per replenishment cycle: σ · L(z), L(z) = φ(z) - z·(1 - Φ(z))
        loss = NORMAL.pdf(z) - z * (1 - service)
        shortage = std * loss
        lot = item.lot_size or d
        return {
            'mean': mean, 'std': std, 'rop': rop, 'safety_stock': item.safety_stock, 'z': z,
            'service': service * 100, 'stockout': (1 - service) * 100, 'expected_shortage': shortage,
            'fill_rate': max(1 - shortage / lot, 0.0) * 100 if lot else 0.0, 'lot': lot,
            'curve': _normal_curve(mean, std, 1.0, points=121, floor=0.0),
            'lt_periods': lt, 'sigma_lt_periods': sigma_lt,
        }

    def _analysis_leadtime(self, item):
        leadtime = item.leadtime_id
        samples = leadtime.samples or []
        bins, width = _histogram(samples)
        return {
            'samples': samples, 'bins': bins,
            'curve': _normal_curve(leadtime.mean_days, leadtime.std_days, len(samples) * width if width else 1.0,
                                   floor=0.0) if len(samples) > 1 else [],
            'mean': leadtime.mean_days, 'std': leadtime.std_days, 'p80': leadtime.p80_days, 'p90': leadtime.p90_days,
            'theoretical': item.lt_theoretical, 'used': item.lt_used,
            'kind': dict(leadtime._fields['kind'].selection).get(leadtime.kind, ''),
            'partner': leadtime.partner_id.display_name or '',
        }

    def _analysis_backtest(self, item, histories):
        profile = item.profile_id
        series = histories.mapped('qty_clean')
        dates = [str(d) for d in histories.mapped('date')]
        method = item.method_used
        if not method or not profile or len(series) <= profile.validation_periods + 2:
            return {}
        n = min(profile.validation_periods, max(len(series) // 3, 1))
        try:
            predicted = forecast_engine.run_method(method, series[:-n], n, profile.season_length)
        except (ValueError, ZeroDivisionError, OverflowError, IndexError):
            return {}
        actual = series[-n:]
        # One-step-ahead errors inside the history (the base of the forecast interval)
        steps = []
        for cut in range(max(len(series) // 2, forecast_engine.METHODS[method].min_periods), len(series)):
            try:
                value = forecast_engine.run_method(method, series[:cut], 1, profile.season_length)[0]
            except (ValueError, ZeroDivisionError, OverflowError, IndexError):
                continue
            steps.append({'date': dates[cut], 'actual': series[cut], 'forecast': value, 'error': value - series[cut]})
        errors = [s['error'] for s in steps]
        cumulative, tracking = 0.0, []
        mad_sum = 0.0
        for i, s in enumerate(steps, start=1):
            cumulative += s['error']
            mad_sum += abs(s['error'])
            mad = mad_sum / i
            tracking.append({'date': s['date'], 'signal': cumulative / mad if mad else 0.0})
        bins, width = _histogram(errors)
        mean_error = statistics.mean(errors) if errors else 0.0
        std_error = statistics.pstdev(errors) if len(errors) > 1 else 0.0
        return {
            'validation': [{'date': d, 'actual': a, 'forecast': p, 'error': p - a}
                           for d, a, p in zip(dates[-n:], actual, predicted)],
            'metrics': forecast_engine.forecast_errors(actual, predicted),
            'steps': steps, 'tracking': tracking,
            'error_bins': bins, 'error_curve': _normal_curve(mean_error, std_error, len(errors) * width if width else 1.0),
            'error_mean': mean_error, 'error_std': std_error,
        }

    def _analysis_seasonality(self, histories, profile):
        if not profile or profile.period != 'month' or len(histories) < 12:
            return {}
        by_month = defaultdict(list)
        by_year = defaultdict(dict)
        for h in histories:
            by_month[h.date.month].append(h.qty_clean)
            by_year[h.date.year][h.date.month] = h.qty_clean
        overall = statistics.mean([v for values in by_month.values() for v in values]) or 1.0
        index = [round(statistics.mean(by_month[m]) / overall * 100, 2) if by_month.get(m) else None
                 for m in range(1, 13)]
        years = sorted(by_year)[-3:]
        return {
            'index': index,
            'years': [{'year': y, 'values': [by_year[y].get(m) for m in range(1, 13)]} for y in years],
        }

    def _analysis_decomposition(self, histories, profile):
        """Additive decomposition: centered moving average (trend), mean deviation by
        season (seasonal) and what is left (residual)."""
        values = histories.mapped('qty_clean')
        dates = [str(d) for d in histories.mapped('date')]
        m = profile.season_length if profile else 12
        if len(values) < 2 * m:
            return {}
        half = m // 2
        trend = [None] * len(values)
        for i in range(half, len(values) - half):
            window = values[i - half:i + half + 1]
            if m % 2 == 0:
                # 2×m moving average: the ends weigh half
                trend[i] = (sum(window[1:-1]) + (window[0] + window[-1]) / 2) / m
            else:
                trend[i] = sum(window) / m
        deviations = defaultdict(list)
        for i, t in enumerate(trend):
            if t is not None:
                deviations[i % m].append(values[i] - t)
        seasonal_by_pos = {pos: statistics.mean(v) for pos, v in deviations.items()}
        adjust = statistics.mean(seasonal_by_pos.values()) if seasonal_by_pos else 0.0
        seasonal = [round(seasonal_by_pos.get(i % m, 0.0) - adjust, 4) for i in range(len(values))]
        residual = [round(values[i] - trend[i] - seasonal[i], 4) if trend[i] is not None else None
                    for i in range(len(values))]
        strength = None
        res = [r for r in residual if r is not None]
        detrended = [values[i] - trend[i] for i in range(len(values)) if trend[i] is not None]
        if len(res) > 2 and statistics.pvariance(detrended):
            # Seasonal strength (Hyndman): 1 - Var(residual) / Var(seasonal + residual)
            strength = max(0.0, 1 - statistics.pvariance(res) / statistics.pvariance(detrended)) * 100
        return {'dates': dates, 'values': values, 'trend': [round(t, 4) if t is not None else None for t in trend],
                'seasonal': seasonal, 'residual': residual, 'seasonal_strength': strength}

    def _analysis_montecarlo(self, item, lines, sigma, period_days, runs=500):
        """Projected stock over the horizon, simulated day by day with random demand (normal
        around the plan) and random lead time, under the min/max (reorder point / maximum)
        policy: P10-P50-P90 of the stock at the end of each period and the probability of a
        stockout in the period."""
        if not lines:
            return {}
        rng = random.Random(item.id)
        min_qty = item.min_qty or item.reorder_point
        max_qty = item.max_qty or (min_qty + (item.lot_size or item.demand_mean))
        start = item.qty_available
        periods = [(line, (line.date_stop - line.date).days + 1) for line in lines]
        # Daily demand: the plan spread over the days, σ of the period scaled by √days
        daily = [(line.qty_final / days, sigma / math.sqrt(days), days) for line, days in periods]
        horizon = len(periods)
        stocks = [[0.0] * runs for __ in range(horizon)]
        stockouts = [0] * horizon
        demanded = served = 0.0
        for r in range(runs):
            stock = start
            pipeline = []  # [arrival day, qty]
            day = 0
            for t, (mean, std, days) in enumerate(daily):
                short = False
                for __ in range(days):
                    if pipeline:
                        stock += sum(q for d, q in pipeline if d == day)
                        pipeline = [(d, q) for d, q in pipeline if d != day]
                    demand = max(rng.gauss(mean, std), 0.0) if std else mean
                    demanded += demand
                    served += min(demand, stock)
                    if demand > stock:
                        short = True
                    stock = max(stock - demand, 0.0)
                    position = stock + sum(q for __, q in pipeline)
                    if position <= min_qty:
                        lead = rng.gauss(item.lt_used, item.lt_real_std) if item.lt_real_std else item.lt_used
                        pipeline.append((day + max(int(round(lead)), 1), max_qty - position))
                    day += 1
                stockouts[t] += short
                stocks[t][r] = stock

        def pct(values, rank):
            return forecast_engine.percentile(values, rank)

        return {
            'runs': runs, 'start': start, 'min': min_qty, 'max': max_qty, 'safety_stock': item.safety_stock,
            'periods': [{
                'date': str(line.date), 'plan': line.qty_final,
                'p10': pct(stocks[t], 10), 'p50': pct(stocks[t], 50), 'p90': pct(stocks[t], 90),
                'stockout': stockouts[t] / runs * 100,
            } for t, (line, __) in enumerate(periods)],
            'fill_rate': served / demanded * 100 if demanded else 100.0,
        }

    # ── Portafolio ──────────────────────────────────────────────────────────

    @api.model
    def get_portfolio_data(self):
        items = self.search([('last_run_id', '!=', False), ('company_id', 'in', self.env.companies.ids)])
        since = fields.Date.context_today(self) - relativedelta(months=12)
        values = dict(self.env['demand.planning.history']._read_group(
            [('item_id', 'in', items.ids), ('date', '>=', since)], ['item_id'], ['value:sum']))
        rows = []
        for item in items:
            value = values.get(item, 0.0)
            if not value:
                value = item.demand_mean * 12 * item.product_id.with_company(item.company_id).standard_price
            rows.append({'id': item.id, 'name': item.product_id.display_name, 'abc': item.abc_class or 'C',
                         'xyz': item.xyz_class or 'Z', 'value': value, 'demand': item.demand_mean,
                         'cv': item.demand_std / item.demand_mean if item.demand_mean else 0.0,
                         'pattern': dict(forecast_engine.PATTERNS).get(item.pattern, ''),
                         'method': dict(forecast_engine.method_selection()).get(item.method_used, '') or _('Sin método')})
        rows.sort(key=lambda r: -r['value'])
        total = sum(r['value'] for r in rows) or 1.0
        cumulative = 0.0
        for i, row in enumerate(rows, start=1):
            cumulative += row['value']
            row['cumulative'] = cumulative / total * 100
            row['share_items'] = i / len(rows) * 100
        company = self.env.company
        methods = defaultdict(int)
        patterns = defaultdict(int)
        for row in rows:
            methods[row['method']] += 1
            patterns[row['pattern'] or _('Sin historia')] += 1
        matrix = defaultdict(int)
        for row in rows:
            matrix[row['abc'] + row['xyz']] += 1
        return {
            'rows': rows, 'a_cut': company.dp_abc_a_percent, 'b_cut': company.dp_abc_b_percent,
            'x_cut': company.dp_xyz_x_cv, 'y_cut': company.dp_xyz_y_cv,
            'methods': sorted(methods.items(), key=lambda m: -m[1]),
            'patterns': sorted(patterns.items(), key=lambda m: -m[1]),
            'matrix': dict(matrix),
        }
