# -*- coding: utf-8 -*-

import secrets

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = 'res.company'

    sgfa_api_key = fields.Char(
        string='API Key de Integración SGFA',
        copy=False,
        groups='base.group_system',
        help=(
            'Clave secreta de autenticación para los endpoints REST de integración'
        ),
    )

    sgfa_user_id = fields.Many2one(
        'res.users',
        string='Usuario de Integración SGFA',
        copy=False,
        groups='base.group_system',
        domain="[('share', '=', False)]",
        help=(
            'Usuario con el que se crean las Órdenes de Venta recibidas desde SGFA '
            '(Creado por, Vendedor y autor en el chatter). Es obligatorio para '
            'recibir órdenes por la integración.'
        ),
    )

    @api.constrains('sgfa_user_id')
    def _check_sgfa_user_company(self):
        """Valida que el usuario de integración tenga acceso a la compañía."""
        for company in self.sudo():
            if company.sgfa_user_id and company not in company.sgfa_user_id.company_ids:
                raise ValidationError(
                    f"El usuario de integración SGFA '{company.sgfa_user_id.name}' "
                    f"no tiene acceso a la compañía '{company.name}'."
                )

    def action_generate_sgfa_api_key(self):
        self.ensure_one()
        self.sgfa_api_key = secrets.token_urlsafe(32)
