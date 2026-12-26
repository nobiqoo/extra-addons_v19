# -*- coding: utf-8 -*-

from odoo import models, api, _
from odoo.exceptions import UserError


class ResUsers(models.Model):
    _inherit = "res.users"

    def write(self, vals):
        # Permitir writes internos durante create
        return super(
            ResUsers,
            self.with_context(allow_internal_write=True)
        ).write(vals)

    @api.model
    def create(self, vals):
        # Permitir writes internos durante create
        return super(
            ResUsers,
            self.with_context(allow_internal_write=True)
        ).create(vals)
