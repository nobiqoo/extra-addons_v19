# -*- coding: utf-8 -*-
"""Utilidades compartidas: parámetros, distancias y fechas que llegan de la app."""
import math
from datetime import datetime, timezone

from odoo import _
from odoo.exceptions import ValidationError

# Parámetros del módulo (ir.config_parameter) y su valor por defecto.
PARAMS = {
    'default_radius_m': 100,       # radio de geocerca de un PDV nuevo
    'min_accuracy_m': 50,          # precisión mínima aceptada en el check-in
    'gps_timeout_s': 60,           # tiempo máximo esperando una buena lectura
    'max_clock_skew_min': 10,      # diferencia de reloj que marca la visita como sospechosa
    'route_days_ahead': 7,         # días de rutero que descarga la app
    'session_days': 7,             # días que la app deja entrar sin red
    'token_days': 30,              # vigencia del token en el servidor
    'max_login_attempts': 5,
    'lock_minutes': 15,
    'workday_close_hour': 20,      # hora local de cierre automático de jornada
    'policy_version': '1',
}

DEFAULT_POLICY_TEXT = (
    "Autorizo de manera previa, expresa e informada el tratamiento de mis datos personales, "
    "incluida mi ubicación geográfica, durante mi jornada laboral y únicamente para verificar "
    "el cumplimiento de las visitas programadas a los puntos de venta, de acuerdo con la "
    "Ley 1581 de 2012 y la política de tratamiento de datos de la compañía."
)


def get_param(env, name):
    """Lee un parámetro del módulo con su tipo (el del valor por defecto)."""
    default = PARAMS[name]
    value = env['ir.config_parameter'].sudo().get_param('odone_field_force.%s' % name)
    if value in (None, False, ''):
        return default
    if isinstance(default, int):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default
    return value


def haversine_m(lat1, lng1, lat2, lng2):
    """Distancia en metros entre dos coordenadas."""
    radius = 6371000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def parse_app_datetime(value, label='fecha'):
    """Convierte una fecha ISO 8601 de la app a datetime UTC sin zona (formato de Odoo)."""
    if not value or not isinstance(value, str):
        raise ValidationError(_("Falta la %s del registro.", label))
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError:
        raise ValidationError(_("La %(label)s «%(value)s» no tiene un formato válido.", label=label, value=value))
    if parsed.tzinfo:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.replace(microsecond=0)


def parse_coordinate(data, prefix=''):
    """Devuelve (lat, lng, precisión) validados o lanza ValidationError."""
    try:
        lat = float(data.get(prefix + 'lat'))
        lng = float(data.get(prefix + 'lng'))
    except (TypeError, ValueError):
        raise ValidationError(_("El registro no trae una ubicación válida."))
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValidationError(_("La ubicación del registro está fuera de rango."))
    try:
        accuracy = float(data.get(prefix + 'accuracy') or 0.0)
    except (TypeError, ValueError):
        accuracy = 0.0
    return lat, lng, accuracy
