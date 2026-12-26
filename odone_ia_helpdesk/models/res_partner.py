# -*- coding: utf-8 -*-
from odoo import fields, models

ODOO_VERSIONS = [
    ('15.0', '15.0'),
    ('16.0', '16.0'),
    ('17.0', '17.0'),
    ('18.0', '18.0'),
    ('19.0', '19.0'),
]


class ResPartner(models.Model):
    _inherit = 'res.partner'

    ssh_connection = fields.Char(
        string='SSH conexión',
        help='Conexión SSH a la base del cliente (ej: usuario@host). La IA la '
             'usa únicamente en modo SOLO LECTURA para validar el caso contra '
             'los datos reales.')
    ia_odoo_version = fields.Selection(
        ODOO_VERSIONS, string='Versión Odoo (IA)',
        help='Versión de Odoo del cliente; determina el repositorio y la rama '
             'base que usa la IA para el diagnóstico.')
