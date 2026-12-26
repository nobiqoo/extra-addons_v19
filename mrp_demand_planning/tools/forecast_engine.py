# -*- coding: utf-8 -*-
"""
Forecast engine of the demand planning, in plain Python (no numpy, statsmodels...)
so it runs on any Odoo.sh or on-premise server without extra dependencies.

A series is a list of floats, one per period, oldest first. Every method receives the
series, the number of periods to forecast and the season length, and returns the
list of forecasts. Methods are plugins: another module can add one with
``register_method`` and it becomes available in the profiles and in the automatic
selection without touching the rest of the module.
"""
import math
import statistics
from collections import namedtuple

Method = namedtuple('Method', ['code', 'label', 'function', 'patterns', 'min_periods'])

METHODS = {}

# Patterns of demand (Syntetos-Boylan classification)
SMOOTH = 'smooth'
INTERMITTENT = 'intermittent'
ERRATIC = 'erratic'
LUMPY = 'lumpy'
NO_HISTORY = 'no_history'
PATTERNS = [
    (SMOOTH, 'Estable'),
    (INTERMITTENT, 'Intermitente'),
    (ERRATIC, 'Errática'),
    (LUMPY, 'Irregular'),
    (NO_HISTORY, 'Sin historia'),
]
ADI_LIMIT = 1.32
CV2_LIMIT = 0.49


def register_method(code, label, patterns=None, min_periods=2):
    """Decorator to add a forecast method to the library.

    :param patterns: demand patterns where the automatic selection tries the method
        (None: all the patterns with history)
    :param min_periods: periods of history the method needs
    """
    def decorator(function):
        METHODS[code] = Method(code, label, function, patterns, min_periods)
        return function
    return decorator


def method_selection():
    return [(method.code, method.label) for method in METHODS.values()]


# ── Helpers ─────────────────────────────────────────────────────────────────

def _mean(values):
    return sum(values) / len(values) if values else 0.0


def _std(values):
    return statistics.pstdev(values) if len(values) > 1 else 0.0


def _clip(values):
    return [max(value, 0.0) for value in values]


def _sse_params(series, fit, grid):
    """Pick the parameters of grid with the smallest in-sample squared error."""
    best = None
    for params in grid:
        fitted = fit(series, *params)
        error = sum((actual - predicted) ** 2 for actual, predicted in zip(series[1:], fitted[1:]))
        if best is None or error < best[0]:
            best = (error, params)
    return best[1]


GRID = [0.1, 0.2, 0.3, 0.5, 0.7, 0.9]


# ── Stable demand ───────────────────────────────────────────────────────────

@register_method('moving_average', 'Promedio móvil', patterns=[SMOOTH, ERRATIC], min_periods=3)
def moving_average(series, horizon, season_length=12, window=3):
    window = min(window, len(series))
    return [_mean(series[-window:])] * horizon


@register_method('weighted_average', 'Promedio móvil ponderado', patterns=[SMOOTH, ERRATIC], min_periods=3)
def weighted_average(series, horizon, season_length=12, window=3):
    window = min(window, len(series))
    weights = list(range(1, window + 1))
    value = sum(w * v for w, v in zip(weights, series[-window:])) / sum(weights)
    return [value] * horizon


@register_method('moving_median', 'Mediana móvil (robusta a picos)', patterns=[SMOOTH, ERRATIC, LUMPY], min_periods=3)
def moving_median(series, horizon, season_length=12, window=6):
    window = min(window, len(series))
    return [statistics.median(series[-window:])] * horizon


def _ses_fit(series, alpha):
    level = series[0]
    fitted = [level]
    for value in series[1:]:
        fitted.append(level)
        level = alpha * value + (1 - alpha) * level
    return fitted, level


@register_method('ses', 'Suavizado exponencial simple', patterns=[SMOOTH, ERRATIC], min_periods=3)
def simple_exponential_smoothing(series, horizon, season_length=12):
    alpha = _sse_params(series, lambda s, a: _ses_fit(s, a)[0], [(a,) for a in GRID])[0]
    return [_ses_fit(series, alpha)[1]] * horizon


# ── Trend ───────────────────────────────────────────────────────────────────

def _holt_fit(series, alpha, beta):
    level, trend = series[0], (series[1] - series[0]) if len(series) > 1 else 0.0
    fitted = [level]
    for value in series[1:]:
        fitted.append(level + trend)
        previous_level = level
        level = alpha * value + (1 - alpha) * (level + trend)
        trend = beta * (level - previous_level) + (1 - beta) * trend
    return fitted, level, trend


@register_method('holt', 'Holt (tendencia)', patterns=[SMOOTH, ERRATIC], min_periods=4)
def holt(series, horizon, season_length=12):
    grid = [(a, b) for a in GRID for b in (0.1, 0.2, 0.3)]
    alpha, beta = _sse_params(series, lambda s, a, b: _holt_fit(s, a, b)[0], grid)
    __, level, trend = _holt_fit(series, alpha, beta)
    # Damped trend: an undamped one quickly explodes on short series
    phi, forecast, damping = 0.9, [], 0.0
    for step in range(1, horizon + 1):
        damping += phi ** step
        forecast.append(level + damping * trend)
    return _clip(forecast)


@register_method('linear_regression', 'Regresión lineal', patterns=[SMOOTH, ERRATIC], min_periods=4)
def linear_regression(series, horizon, season_length=12):
    n = len(series)
    x_mean, y_mean = (n - 1) / 2, _mean(series)
    sxx = sum((x - x_mean) ** 2 for x in range(n))
    slope = sum((x - x_mean) * (y - y_mean) for x, y in enumerate(series)) / sxx if sxx else 0.0
    intercept = y_mean - slope * x_mean
    return _clip([intercept + slope * (n + step) for step in range(horizon)])


# ── Seasonality ─────────────────────────────────────────────────────────────

def _seasonal_indexes(series, season_length, multiplicative):
    seasons = len(series) // season_length
    averages = [_mean(series[i * season_length:(i + 1) * season_length]) for i in range(seasons)]
    indexes = []
    for position in range(season_length):
        values = []
        for season, average in enumerate(averages):
            value = series[season * season_length + position]
            if multiplicative:
                values.append(value / average if average else 1.0)
            else:
                values.append(value - average)
        indexes.append(_mean(values))
    return indexes


def _holt_winters_fit(series, season_length, alpha, beta, gamma, multiplicative):
    seasonal = _seasonal_indexes(series, season_length, multiplicative)
    first = series[:season_length]
    level = _mean(first)
    second = series[season_length:2 * season_length]
    trend = (_mean(second) - level) / season_length if len(second) == season_length else 0.0
    fitted = []
    for index, value in enumerate(series):
        season = seasonal[index % season_length]
        predicted = (level + trend) * season if multiplicative else level + trend + season
        fitted.append(predicted)
        previous_level = level
        if multiplicative:
            level = alpha * (value / season if season else value) + (1 - alpha) * (level + trend)
        else:
            level = alpha * (value - season) + (1 - alpha) * (level + trend)
        trend = beta * (level - previous_level) + (1 - beta) * trend
        if multiplicative:
            seasonal[index % season_length] = gamma * (value / level if level else 1.0) + (1 - gamma) * season
        else:
            seasonal[index % season_length] = gamma * (value - level) + (1 - gamma) * season
    return fitted, level, trend, seasonal


def _holt_winters(series, horizon, season_length, multiplicative):
    grid = [(a, b, g) for a in (0.1, 0.3, 0.5) for b in (0.05, 0.1) for g in (0.1, 0.3)]
    alpha, beta, gamma = _sse_params(
        series, lambda s, a, b, g: _holt_winters_fit(s, season_length, a, b, g, multiplicative)[0], grid)
    __, level, trend, seasonal = _holt_winters_fit(series, season_length, alpha, beta, gamma, multiplicative)
    start = len(series)
    forecast = []
    for step in range(1, horizon + 1):
        season = seasonal[(start + step - 1) % season_length]
        forecast.append((level + step * trend) * season if multiplicative else level + step * trend + season)
    return _clip(forecast)


@register_method('holt_winters_add', 'Holt-Winters aditivo', patterns=[SMOOTH, ERRATIC], min_periods=24)
def holt_winters_additive(series, horizon, season_length=12):
    return _holt_winters(series, horizon, season_length, multiplicative=False)


@register_method('holt_winters_mul', 'Holt-Winters multiplicativo', patterns=[SMOOTH, ERRATIC], min_periods=24)
def holt_winters_multiplicative(series, horizon, season_length=12):
    if min(series) <= 0:
        # Undefined with zero periods: fall back to the additive version
        return _holt_winters(series, horizon, season_length, multiplicative=False)
    return _holt_winters(series, horizon, season_length, multiplicative=True)


@register_method('seasonal_index', 'Índices estacionales', patterns=[SMOOTH, ERRATIC], min_periods=24)
def seasonal_index(series, horizon, season_length=12):
    indexes = _seasonal_indexes(series, season_length, multiplicative=True)
    base = _mean(series[-season_length:]) / (_mean(indexes) or 1.0)
    start = len(series)
    return _clip([base * indexes[(start + step) % season_length] for step in range(horizon)])


# ── Intermittent demand ─────────────────────────────────────────────────────

def _croston_core(series, alpha, variant):
    demands = [(index, value) for index, value in enumerate(series) if value > 0]
    if not demands:
        return 0.0
    size = demands[0][1]
    interval = demands[0][0] + 1
    last_index = demands[0][0]
    for index, value in demands[1:]:
        size = alpha * value + (1 - alpha) * size
        interval = alpha * (index - last_index) + (1 - alpha) * interval
        last_index = index
    value = size / interval if interval else size
    if variant == 'sba':
        value *= 1 - alpha / 2
    return value


@register_method('croston', 'Croston', patterns=[INTERMITTENT, LUMPY], min_periods=4)
def croston(series, horizon, season_length=12, alpha=0.1):
    return [_croston_core(series, alpha, 'croston')] * horizon


@register_method('sba', 'Syntetos-Boylan (SBA)', patterns=[INTERMITTENT, LUMPY], min_periods=4)
def sba(series, horizon, season_length=12, alpha=0.1):
    return [_croston_core(series, alpha, 'sba')] * horizon


@register_method('tsb', 'Teunter-Syntetos-Babai (TSB)', patterns=[INTERMITTENT, LUMPY], min_periods=4)
def tsb(series, horizon, season_length=12, alpha=0.1, beta=0.1):
    nonzero = [value for value in series if value > 0]
    if not nonzero:
        return [0.0] * horizon
    probability = len(nonzero) / len(series)
    size = nonzero[0]
    for value in series:
        if value > 0:
            probability = beta + (1 - beta) * probability
            size = alpha * value + (1 - alpha) * size
        else:
            probability = (1 - beta) * probability
    return [probability * size] * horizon


# ── Pattern, errors and selection ───────────────────────────────────────────

def classify_pattern(series):
    """Syntetos-Boylan: average demand interval (ADI) and squared CV of the sizes."""
    nonzero = [value for value in series if value > 0]
    if not nonzero:
        return NO_HISTORY, 0.0, 0.0
    adi = len(series) / len(nonzero)
    mean = _mean(nonzero)
    cv2 = (_std(nonzero) / mean) ** 2 if mean else 0.0
    if adi < ADI_LIMIT:
        pattern = SMOOTH if cv2 < CV2_LIMIT else ERRATIC
    else:
        pattern = INTERMITTENT if cv2 < CV2_LIMIT else LUMPY
    return pattern, adi, cv2


def forecast_errors(actuals, forecasts):
    """MAPE and WAPE in %, MAE and bias (forecast - actual, in %) of a validation."""
    pairs = list(zip(actuals, forecasts))
    absolute = [abs(f - a) for a, f in pairs]
    total = sum(actuals)
    nonzero = [(a, f) for a, f in pairs if a]
    return {
        'mae': _mean(absolute),
        'wape': sum(absolute) / total * 100 if total else (0.0 if not sum(absolute) else 100.0),
        'mape': _mean([abs(f - a) / a * 100 for a, f in nonzero]) if nonzero else 0.0,
        'bias': (sum(forecasts[:len(actuals)]) - total) / total * 100 if total else 0.0,
    }


def candidate_methods(pattern, periods, season_length):
    candidates = []
    for method in METHODS.values():
        if method.patterns is not None and pattern not in method.patterns:
            continue
        needed = max(method.min_periods, 2 * season_length if method.min_periods >= 24 else 0)
        if periods >= needed:
            candidates.append(method)
    return candidates


def run_method(code, series, horizon, season_length):
    return _clip(METHODS[code].function(list(series), horizon, season_length))


def select_method(series, horizon, season_length, validation_periods=6, metric='wape', methods=None):
    """Backtest every candidate on the last validation periods and keep the best one.

    :return: (best code, ranking) where ranking is a list of dicts sorted by error
    """
    pattern = classify_pattern(series)[0]
    candidates = [METHODS[code] for code in methods] if methods else candidate_methods(
        pattern, len(series) - validation_periods, season_length)
    validation_periods = min(validation_periods, max(len(series) // 3, 1))
    train, test = series[:-validation_periods], series[-validation_periods:]
    ranking = []
    for method in candidates:
        if len(train) < method.min_periods:
            continue
        try:
            predicted = run_method(method.code, train, validation_periods, season_length)
        except (ValueError, ZeroDivisionError, OverflowError, IndexError):
            continue
        errors = forecast_errors(test, predicted)
        score = abs(errors['bias']) if metric == 'bias' else errors[metric]
        ranking.append(dict(errors, code=method.code, label=method.label, score=score))
    ranking.sort(key=lambda row: (row['score'], row['mae']))
    if not ranking:
        fallback = 'moving_average' if series else None
        return fallback, []
    return ranking[0]['code'], ranking


def forecast_interval(series, forecast, method_code, season_length, level=0.8):
    """Low and high bounds from the in-sample one-step errors of the method."""
    z = statistics.NormalDist().inv_cdf(0.5 + level / 2)
    errors = []
    for cut in range(max(len(series) // 2, METHODS[method_code].min_periods), len(series)):
        try:
            predicted = run_method(method_code, series[:cut], 1, season_length)[0]
        except (ValueError, ZeroDivisionError, OverflowError, IndexError):
            continue
        errors.append(series[cut] - predicted)
    sigma = math.sqrt(_mean([e ** 2 for e in errors])) if errors else _std(series)
    low, high = [], []
    for step, value in enumerate(forecast, start=1):
        spread = z * sigma * math.sqrt(step if step < 4 else 4)
        low.append(max(value - spread, 0.0))
        high.append(value + spread)
    return low, high


# ── History cleaning ────────────────────────────────────────────────────────

def detect_outliers(series, method='std', threshold=3.0, level_shift_periods=3):
    """Indexes of the high outliers and the upper limit of the base demand.

    A run of at least level_shift_periods consecutive high values is a change of
    level, not an outlier: it is not flagged.
    """
    if method == 'none':
        return [], None

    def upper_limit(sample):
        values = [value for value in sample if value > 0] or sample
        if len(values) < 4:
            return None
        if method == 'iqr':
            quartiles = statistics.quantiles(values, n=4)
            return quartiles[2] + threshold * (quartiles[2] - quartiles[0])
        return _mean(values) + threshold * _std(values)

    shift = level_shift_periods or 0
    if shift and len(series) > shift + 4:
        # The last periods all above the limit of the previous ones: new level
        base_limit = upper_limit(series[:-shift])
        if base_limit is not None and all(value > base_limit for value in series[-shift:]):
            return [i for i, value in enumerate(series[:-shift]) if value > base_limit], base_limit
    limit = upper_limit(series)
    if limit is None:
        return [], None
    return [index for index, value in enumerate(series) if value > limit], limit


def treat_value(series, index, treatment, limit):
    """Value of a flagged period after the treatment of the profile."""
    value = series[index]
    if treatment == 'keep':
        return value
    if treatment == 'cap':
        return min(value, limit)
    others = [v for i, v in enumerate(series) if i != index]
    if treatment == 'median':
        return statistics.median(others) if others else value
    # exclude: replaced by the mean of the other periods so the period does not
    # look like a zero
    return _mean(others) if others else 0.0


# ── Safety stock and lot size ───────────────────────────────────────────────

def service_z(service_level):
    service_level = min(max(service_level, 50.0), 99.99) / 100
    return statistics.NormalDist().inv_cdf(service_level)


def safety_stock(service_level, demand_mean, demand_std, lead_time, lead_time_std):
    """SS = Z · √(LT · σd² + d² · σLT²), with demand and lead time in periods."""
    z = service_z(service_level)
    return z * math.sqrt(max(lead_time, 0.0) * demand_std ** 2 + demand_mean ** 2 * lead_time_std ** 2)


def economic_order_quantity(annual_demand, order_cost, unit_holding_cost):
    if annual_demand <= 0 or order_cost <= 0 or unit_holding_cost <= 0:
        return 0.0
    return math.sqrt(2 * annual_demand * order_cost / unit_holding_cost)


def percentile(values, rank):
    if not values:
        return 0.0
    if len(values) == 1:
        return values[0]
    ordered = sorted(values)
    position = (len(ordered) - 1) * rank / 100
    low = math.floor(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)
