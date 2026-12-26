# -*- coding: utf-8 -*-
"""Pure helpers of the financial engine: periods, safe arithmetic, zones and formatting."""
import math
from datetime import date

from dateutil.relativedelta import relativedelta

MONTHS_ES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic']
MONTHS_ES_LONG = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto',
                  'septiembre', 'octubre', 'noviembre', 'diciembre']

ZONES = [('sana', 'Sana'), ('atencion', 'Atención'), ('riesgo', 'Riesgo'), ('sin_dato', 'Sin dato')]
ZONE_SCORE = {'sana': 100.0, 'atencion': 50.0, 'riesgo': 0.0}

UNITS = [('ratio', 'Veces'), ('pct', 'Porcentaje'), ('days', 'Días'), ('currency', 'Moneda'), ('number', 'Número')]


def month_start(d):
    return date(d.year, d.month, 1)


def month_end(d):
    return month_start(d) + relativedelta(months=1, days=-1)


def add_months(d, months):
    return month_start(d) + relativedelta(months=months)


def month_range(start, end):
    """List of month starts from start to end, both included."""
    result, current = [], month_start(start)
    end = month_start(end)
    while current <= end:
        result.append(current)
        current += relativedelta(months=1)
    return result


def month_label(d):
    return f"{MONTHS_ES[d.month - 1]} {str(d.year)[2:]}"


def month_label_long(d):
    return f"{MONTHS_ES_LONG[d.month - 1]} de {d.year}"


def parse_period(value, default=None):
    """'2026-10', '2026-10-15' or a date -> first day of the month."""
    if not value:
        return default
    if isinstance(value, date):
        return month_start(value)
    text = str(value).strip()[:10]
    parts = text.split('-')
    if len(parts) < 2:
        raise ValueError(f"Período no válido: {value}. Usa AAAA-MM.")
    return date(int(parts[0]), int(parts[1]), 1)


def div(a, b):
    if a is None or b is None:
        return None
    try:
        if abs(b) < 1e-9:
            return None
        return a / b
    except TypeError:
        return None


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def compute_zone(value, direction, green, red):
    """Traffic light: 'higher' -> value >= green is healthy, value < red is risk; 'lower' the opposite."""
    if not is_number(value):
        return 'sin_dato'
    if direction == 'lower':
        if value <= green:
            return 'sana'
        if value > red:
            return 'riesgo'
        return 'atencion'
    if value >= green:
        return 'sana'
    if value < red:
        return 'riesgo'
    return 'atencion'


def fmt_number(value, decimals=0):
    """Colombian format: 1.234.567,89"""
    if not is_number(value):
        return '—'
    text = f"{value:,.{decimals}f}"
    return text.replace(',', '§').replace('.', ',').replace('§', '.')


def fmt_money(value, symbol='$', short=False):
    if not is_number(value):
        return '—'
    if short:
        abs_value = abs(value)
        if abs_value >= 1e9:
            return f"{'-' if value < 0 else ''}{symbol} {fmt_number(abs_value / 1e9, 1)} mil M"
        if abs_value >= 1e6:
            return f"{'-' if value < 0 else ''}{symbol} {fmt_number(abs_value / 1e6, 1)} M"
    return f"{'-' if value < 0 else ''}{symbol} {fmt_number(abs(value), 0)}"


def fmt_value(value, unit, symbol='$', short=False):
    if not is_number(value):
        return '—'
    if unit == 'pct':
        return f"{fmt_number(value, 1)} %"
    if unit == 'days':
        return f"{fmt_number(value, 0)} días"
    if unit == 'ratio':
        return f"{fmt_number(value, 2)} veces"
    if unit == 'currency':
        return fmt_money(value, symbol, short=short)
    return fmt_number(value, 0 if float(value).is_integer() else 2)


def round_or_none(value, digits=2):
    return round(value, digits) if is_number(value) else None


def npv(rate, cashflows):
    """cashflows[0] is t=0."""
    return sum(cf / (1 + rate) ** t for t, cf in enumerate(cashflows))


def irr(cashflows, low=-0.99, high=10.0, tol=1e-7, max_iter=200):
    """Internal rate of return by bisection; None when there is no sign change."""
    f_low, f_high = npv(low, cashflows), npv(high, cashflows)
    if f_low * f_high > 0:
        return None
    for _i in range(max_iter):
        mid = (low + high) / 2
        f_mid = npv(mid, cashflows)
        if abs(f_mid) < tol:
            return mid
        if f_low * f_mid < 0:
            high, f_high = mid, f_mid
        else:
            low, f_low = mid, f_mid
    return (low + high) / 2


def payback(cashflows, rate=None):
    """Years (fractional) to recover the initial investment; None if never."""
    cumulative = 0.0
    for t, cf in enumerate(cashflows):
        value = cf / (1 + rate) ** t if rate is not None else cf
        previous = cumulative
        cumulative += value
        if t > 0 and cumulative >= 0 > previous:
            return t - 1 + (-previous / value if value else 0)
    return None


def annuity_payment(principal, rate, periods):
    if periods <= 0:
        return 0.0
    if abs(rate) < 1e-12:
        return principal / periods
    return principal * rate / (1 - (1 + rate) ** -periods)
