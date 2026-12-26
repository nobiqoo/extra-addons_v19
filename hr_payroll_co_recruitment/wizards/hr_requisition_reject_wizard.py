# -*- coding: utf-8 -*-
from odoo import fields, models


class HrRequisitionRejectWizard(models.TransientModel):
    _name = 'hr.requisition.reject.wizard'
    _description = 'Motivo de devolución o rechazo de requisición'

    requisition_id = fields.Many2one('hr.personnel.requisition', string='Requisición', required=True)
    action = fields.Selection(
        [('return', 'Devolver a Borrador'), ('reject', 'Rechazar')],
        string='Acción', required=True, default='return')
    reason = fields.Text(string='Motivo', required=True)

    def action_confirm(self):
        self.ensure_one()
        if self.action == 'reject':
            self.requisition_id._action_reject(self.reason)
        else:
            self.requisition_id._action_return(self.reason)
        return {'type': 'ir.actions.act_window_close'}
