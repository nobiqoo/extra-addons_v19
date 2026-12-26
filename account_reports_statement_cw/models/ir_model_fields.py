# -*- coding: utf-8 -*-

from odoo import api, models
from odoo.fields import Domain


class IrModelFields(models.Model):
    _inherit = 'ir.model.fields'

    # Solo con el contexto que pone el selector de campos de las columnas del
    # informe: se muestra y se busca también por el nombre técnico.

    @api.depends_context('statement_field_search')
    def _compute_display_name(self):
        super()._compute_display_name()
        if self.env.context.get('statement_field_search'):
            for field in self:
                field.display_name = f'{field.display_name} [{field.name}]'

    def _search_display_name(self, operator, value):
        domain = super()._search_display_name(operator, value)
        if self.env.context.get('statement_field_search') and value and operator in ('ilike', 'like', '=ilike', '=like', '='):
            domain |= Domain('name', operator, value)
        return domain
