# -*- coding: utf-8 -*-
"""Fechas hábiles y conversión a la hora local de la compañía.

Odoo guarda los Datetime en UTC. Un festivo colombiano de día completo queda,
por ejemplo, de 05:00 UTC a 04:59 UTC del día siguiente; un accidente a las
10 p. m. en Bogotá queda con fecha UTC del día siguiente. Por eso todo se
convierte a la zona horaria del calendario de la compañía antes de tomar el día.
"""
from datetime import datetime, time, timedelta

import pytz

DEFAULT_TZ = 'America/Bogota'


def company_tz(company):
    """Zona del calendario de la compañía. Si quedó en UTC o vacía (frecuente cuando la
    base se creó con un usuario sin zona), se usa la de la compañía o America/Bogota."""
    tz = company.resource_calendar_id.tz
    if not tz or tz == 'UTC':
        tz = company.partner_id.tz or DEFAULT_TZ
    return pytz.timezone(tz)


def to_local_date(company, dt):
    """Día local (en la zona de la compañía) de un Datetime UTC naive de Odoo."""
    if not dt:
        return False
    return pytz.utc.localize(dt).astimezone(company_tz(company)).date()


def local_day_bounds_utc(company, date_from, date_to):
    """Inicio y fin, en UTC naive, de los días locales date_from..date_to."""
    tz = company_tz(company)
    start = tz.localize(datetime.combine(date_from, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
    end = tz.localize(datetime.combine(date_to, time.max)).astimezone(pytz.utc).replace(tzinfo=None)
    return start, end


def public_holidays(env, company, date_from, date_to):
    """Días locales cubiertos por festivos globales (Ausencias > Configuración > Días festivos)."""
    calendar = company.resource_calendar_id
    start, end = local_day_bounds_utc(company, date_from, date_to)
    leaves = env['resource.calendar.leaves'].sudo().search([
        ('resource_id', '=', False),
        ('company_id', 'in', [company.id, False]),
        ('calendar_id', 'in', [calendar.id, False]),
        ('date_from', '<=', end),
        ('date_to', '>=', start),
    ])
    tz = company_tz(company)
    days = set()
    for leave in leaves:
        # Un día local es festivo si la ausencia global cubre al menos 12 horas de él.
        day = to_local_date(company, leave.date_from) - timedelta(days=1)
        last = to_local_date(company, leave.date_to) + timedelta(days=1)
        while day <= last:
            d_start = tz.localize(datetime.combine(day, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
            d_end = d_start + timedelta(days=1)
            overlap = (min(d_end, leave.date_to) - max(d_start, leave.date_from)).total_seconds()
            if overlap >= 12 * 3600:
                days.add(day)
            day += timedelta(days=1)
    return days


def is_business_day(day, holidays):
    return day.weekday() < 5 and day not in holidays


def add_business_days(env, company, start_date, days):
    """Fecha en que se cumplen ``days`` días hábiles contados desde el día
    siguiente a ``start_date`` (lunes a viernes, sin festivos cargados)."""
    holidays = public_holidays(env, company, start_date, start_date + timedelta(days=days * 3 + 15))
    current = start_date
    counted = 0
    while counted < days:
        current += timedelta(days=1)
        if is_business_day(current, holidays):
            counted += 1
    return current


def business_days_between(env, company, date_from, date_to):
    holidays = public_holidays(env, company, date_from, date_to)
    count = 0
    day = date_from
    while day <= date_to:
        if is_business_day(day, holidays):
            count += 1
        day += timedelta(days=1)
    return count
