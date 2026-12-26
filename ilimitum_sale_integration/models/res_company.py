# -*- coding: utf-8 -*-

import secrets

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    ilimitum_api_key = fields.Char(
        string='API Key de Integración Ilimitum',
        copy=False,
        groups='base.group_system',
        help=(
            'Clave secreta de autenticación para los endpoints REST de '
            'integración con el sistema propio de Ilimitum (Clientes y '
            'Órdenes de Venta).'
        ),
    )

    ilimitum_integration_user_id = fields.Many2one(
        comodel_name='res.users',
        string='Usuario de integración Ilimitum',
        copy=False,
        domain="[('share', '=', False)]",
        groups='base.group_system',
        help=(
            'Usuario con el que se registran los clientes y las órdenes de '
            'venta creados por la API de Ilimitum (autor, vendedor y '
            'chatter). Si se deja vacío, quedan a nombre del usuario público.'
        ),
    )

    def action_generate_ilimitum_api_key(self):
        self.ensure_one()
        self.ilimitum_api_key = secrets.token_urlsafe(32)
