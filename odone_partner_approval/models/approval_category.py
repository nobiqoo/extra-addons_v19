# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ApprovalCategory(models.Model):
    _inherit = 'approval.category'

    approval_type = fields.Selection(selection_add=[('partner', 'Aprobar tercero')])

    @api.onchange('approval_type')
    def _onchange_approval_type(self):
        parent = getattr(super(), '_onchange_approval_type', None)
        if parent:
            parent()
        if self.approval_type == 'partner':
            self.has_partner = 'required'
