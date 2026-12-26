# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    safra_kiss_url = fields.Char(string='URL de KISS (Api-Gateway)', config_parameter='safra_kiss.url',
                                 help='p. ej. https://kiss.safrasas.com:9800')
    safra_kiss_client_id = fields.Char(string='Usuario de servicio KISS', config_parameter='safra_kiss.client_id')
    safra_kiss_client_secret = fields.Char(string='Clave del usuario de servicio KISS', config_parameter='safra_kiss.client_secret')
    safra_kiss_timeout = fields.Integer(string='Tiempo de espera (s)', config_parameter='safra_kiss.timeout', default=15)
    safra_kiss_dias_atras = fields.Integer(string='Días hacia atrás para pendientes', config_parameter='safra_kiss.dias_atras', default=15)
