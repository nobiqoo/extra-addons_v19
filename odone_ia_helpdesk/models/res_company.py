# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    ia_runner_host = fields.Char(
        string='Host servidor IA',
        default='148.113.207.234',
        help='Host o IP del servidor donde corre el Odone IA Ticket Runner.')
    ia_runner_port = fields.Integer(
        string='Puerto servidor IA', default=8100)
    ia_runner_user = fields.Char(
        string='Usuario servidor IA', default='ubuntu',
        help='Usuario SSH del servidor IA (referencial, para administración).')
    ia_runner_password = fields.Char(
        string='Contraseña servidor IA',
        help='Contraseña del usuario SSH del servidor IA (referencial, para '
             'administración). El consumo del servicio usa la API key.')
    ia_runner_api_key = fields.Char(
        string='API Key servidor IA',
        help='Llave enviada en el header X-API-Key para consumir el runner.')

    def _ia_runner_base_url(self):
        self.ensure_one()
        host = (self.ia_runner_host or '').strip()
        port = self.ia_runner_port or 8100
        return 'http://%s:%s' % (host, port)
