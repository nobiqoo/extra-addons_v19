# -*- coding: utf-8 -*-
"""Motor de amortización de créditos bancarios (cuota fija, base 30/360).

- Las cuotas vencen el ``payment_day`` de cada mes; si el mes no tiene ese
  día, vencen el último día del mes.
- La tasa es nominal anual; la tasa mensual es ``tasa / 12`` y la diaria
  ``tasa / 360``.
- Los intereses de cada cuota se calculan sobre el saldo, por los días
  (30/360) transcurridos entre el vencimiento anterior y el de la cuota.
"""
import calendar
import math

from dateutil.relativedelta import relativedelta


def clamp_day(date, day):
    """Devuelve ``date`` con el día ``day`` o el último día del mes."""
    last_day = calendar.monthrange(date.year, date.month)[1]
    return date.replace(day=min(day, last_day))


def is_month_end(date):
    return date.day == calendar.monthrange(date.year, date.month)[1]


def days_360(date_from, date_to):
    """Días entre dos fechas con base 30/360 (fin de mes = día 30)."""
    if not date_from or not date_to or date_to <= date_from:
        return 0
    d1 = 30 if (date_from.day >= 30 or is_month_end(date_from)) else date_from.day
    d2 = 30 if (date_to.day >= 30 or is_month_end(date_to)) else date_to.day
    return (date_to.year - date_from.year) * 360 + (date_to.month - date_from.month) * 30 + (d2 - d1)


def first_due_date(start_date, payment_day):
    """Primer vencimiento después de ``start_date``.

    Se usa el mismo mes solo si alcanza un periodo completo (p. ej. inicio el
    1 y día de pago 31); en otro caso, el mes siguiente.
    """
    candidate = clamp_day(start_date, payment_day)
    if candidate > start_date and days_360(start_date, candidate) >= 28:
        return candidate
    return clamp_day(start_date + relativedelta(months=1), payment_day)


def due_dates(first_date, payment_day, count):
    """``count`` vencimientos mensuales a partir de ``first_date``."""
    return [clamp_day(first_date + relativedelta(months=i), payment_day) for i in range(count)]


def annuity(balance, annual_rate, periods):
    """Valor de la cuota fija (capital + intereses)."""
    if periods <= 0:
        return 0.0
    rate = (annual_rate or 0.0) / 100.0 / 12.0
    if not rate:
        return balance / periods
    return balance * rate / (1 - (1 + rate) ** -periods)


def period_interest(balance, annual_rate, date_from, date_to):
    return balance * (annual_rate or 0.0) / 100.0 / 360.0 * days_360(date_from, date_to)


def periods_for_payment(balance, annual_rate, payment):
    """Número de cuotas necesarias para pagar ``balance`` con ``payment``."""
    if payment <= 0:
        return 0
    rate = (annual_rate or 0.0) / 100.0 / 12.0
    if not rate:
        return math.ceil(balance / payment)
    value = 1 - balance * rate / payment
    if value <= 0:
        return 0
    return math.ceil(-math.log(value) / math.log(1 + rate) - 1e-9)


def build_schedule(amount, annual_rate, start_date, dates, round_fn=lambda x: round(x, 2)):
    """Genera la tabla para ``amount`` con los vencimientos ``dates``.

    :return: lista de dicts ``{'date', 'principal', 'interest'}``.
    """
    lines = []
    balance = amount
    prev = start_date
    payment = annuity(amount, annual_rate, len(dates))
    for index, date in enumerate(dates):
        interest = round_fn(period_interest(balance, annual_rate, prev, date))
        if index == len(dates) - 1:
            principal = round_fn(balance)
        else:
            principal = round_fn(min(max(payment - interest, 0.0), balance))
        lines.append({'date': date, 'principal': principal, 'interest': interest})
        balance = round_fn(balance - principal)
        prev = date
    return lines
