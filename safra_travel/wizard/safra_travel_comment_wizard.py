# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.exceptions import UserError


class SafraTravelCommentWizard(models.TransientModel):
    _name = 'safra.travel.comment.wizard'
    _description = 'Aprobar, rechazar o cancelar con comentario'

    res_model = fields.Char(required=True)
    res_id = fields.Integer(required=True)
    action = fields.Selection(
        [('approve', 'Aprobar'), ('reject', 'Rechazar'), ('cancel', 'Cancelar')], required=True)
    comment = fields.Text(string='Comentario')
    comment_required = fields.Boolean(compute='_compute_comment_required')

    @api.depends('action')
    def _compute_comment_required(self):
        for wizard in self:
            wizard.comment_required = wizard.action in ('reject', 'cancel')

    def action_confirm(self):
        self.ensure_one()
        if self.res_model not in ('safra.travel', 'safra.travel.ticket.request'):
            raise UserError(self.env._('Documento no soportado.'))
        if self.comment_required and not (self.comment or '').strip():
            raise UserError(self.env._('El comentario es obligatorio para rechazar o cancelar.'))
        record = self.env[self.res_model].browse(self.res_id)
        getattr(record, '_do_%s' % self.action)(self.comment)
        return {'type': 'ir.actions.act_window_close'}
