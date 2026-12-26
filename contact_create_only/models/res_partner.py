# -*- coding: utf-8 -*-

from odoo import models, api, _
from odoo.exceptions import UserError


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    def create(self, vals):
        # Permitir writes internos durante create
        return super(
            ResPartner,
            self.with_context(allow_internal_write=True)
        ).create(vals)

    def write(self, vals):
        # Si el usuario pertenece al grupo
        if self.env.user.has_group('contact_create_only.group_contact_create_only'):

            # Permitir writes internos
            if self.env.context.get('allow_internal_write'):
                return super().write(vals)

            # Bloquear edición manual
            raise UserError(_("No tienes permisos para editar contactos."))

        return super().write(vals)
