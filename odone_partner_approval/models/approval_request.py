# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError


class ApprovalRequest(models.Model):
    _inherit = 'approval.request'

    partner_approval_scope = fields.Selection(
        [('both', 'Ventas y compras'), ('sale', 'Ventas'), ('purchase', 'Compras')], 'Habilitar para')
    sagrilaft_missing = fields.Char(related='partner_id.sagrilaft_missing', string='SAGRILAFT pendiente')

    def _partner_requests(self):
        return self.filtered(lambda r: r.category_id.approval_type == 'partner' and r.partner_id)

    def action_approve(self, approver=None):
        for request in self._partner_requests():
            pending = request.partner_id._sagrilaft_pending(request.partner_approval_scope or 'both')
            if pending:
                raise UserError(_('No se puede aprobar a %(partner)s: faltan documentos SAGRILAFT obligatorios '
                                  'o están vencidos: %(documents)s.',
                                  partner=request.partner_id.display_name, documents=', '.join(pending)))
        result = super().action_approve(approver=approver)
        self._partner_approval_sync()
        return result

    def action_refuse(self, approver=None):
        result = super().action_refuse(approver=approver)
        self._partner_approval_sync()
        return result

    def _action_force_approval(self):
        result = super()._action_force_approval()
        self._partner_approval_sync()
        return result

    def _partner_approval_sync(self):
        """Once the request is approved or refused (all the approvers needed), apply it to the partner."""
        for request in self._partner_requests():
            status = request.request_status  # computed from the approvers: reading it brings it up to date
            partner = request.partner_id
            scope = request.partner_approval_scope or 'both'
            missing = (scope in ('both', 'sale') and not partner.sale_approved) or \
                (scope in ('both', 'purchase') and not partner.purchase_approved)
            if status == 'approved' and (missing or partner.partner_approval_state != 'approved'):
                partner._partner_approval_result(request)
            elif status == 'refused' and partner.partner_approval_state != 'refused':
                partner._partner_approval_result(request)
