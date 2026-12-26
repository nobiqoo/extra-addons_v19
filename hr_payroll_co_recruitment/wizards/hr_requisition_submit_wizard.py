# -*- coding: utf-8 -*-
from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrRequisitionSubmitWizard(models.TransientModel):
    """Envío a aprobación de varias requisiciones (p. ej. las hijas de una
    requisición distribuida) en una sola operación, con resumen del resultado."""
    _name = 'hr.requisition.submit.wizard'
    _description = 'Envío masivo de requisiciones a aprobación'

    requisition_ids = fields.Many2many(
        'hr.personnel.requisition', string='Requisiciones seleccionadas',
        default=lambda self: self._default_requisition_ids())
    requisition_count = fields.Integer(string='Seleccionadas', compute='_compute_counts')
    draft_count = fields.Integer(string='En Borrador', compute='_compute_counts')
    done = fields.Boolean(readonly=True)
    sent_count = fields.Integer(string='Enviadas', readonly=True)
    failed_count = fields.Integer(string='No enviadas', readonly=True)
    result = fields.Html(string='Resultado', readonly=True, sanitize=False)

    @api.model
    def _default_requisition_ids(self):
        if self.env.context.get('active_model') != 'hr.personnel.requisition':
            return False
        return [(6, 0, self.env.context.get('active_ids') or [])]

    @api.depends('requisition_ids.state')
    def _compute_counts(self):
        for wizard in self:
            wizard.requisition_count = len(wizard.requisition_ids)
            wizard.draft_count = len(wizard.requisition_ids.filtered(lambda r: r.state == 'draft'))

    def action_submit(self):
        self.ensure_one()
        if not self.requisition_ids:
            raise UserError(_('Seleccione al menos una requisición.'))
        sent, failed = self.requisition_ids._submit_batch()
        self.write({
            'done': True,
            'sent_count': len(sent),
            'failed_count': len(failed),
            'result': self._render_result(sent, failed),
        })
        return {
            'type': 'ir.actions.act_window',
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
            'name': _('Resultado del envío a aprobación'),
        }

    def _render_result(self, sent, failed):
        body = Markup('')
        if sent:
            body += Markup('<p><strong>%s</strong></p><ul>%s</ul>') % (
                _('Enviadas a aprobación (%s):', len(sent)),
                Markup('').join(Markup('<li>%s</li>') % requisition.display_name for requisition in sent))
        if failed:
            body += Markup('<p><strong>%s</strong></p><ul>%s</ul>') % (
                _('No enviadas (%s):', len(failed)),
                Markup('').join(
                    Markup('<li><strong>%s</strong>: %s</li>') % (
                        requisition.display_name,
                        Markup('<br/>').join(escape(line) for line in str(reason).splitlines() if line.strip()))
                    for requisition, reason in failed))
        return body

    def action_close(self):
        return {'type': 'ir.actions.client', 'tag': 'soft_reload'}
