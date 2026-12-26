# -*- coding: utf-8 -*-
from markupsafe import Markup, escape

from odoo import _, fields, models
from odoo.exceptions import UserError


class HrPersonnelRequisition(models.Model):
    """Radicación por Mesa de ayuda: el colaborador sin usuario en Odoo diligencia
    el formulario (Encuestas), se crean el ticket y la requisición en Borrador, y
    cada cambio de estado de la requisición mueve el ticket y le avisa por correo."""
    _inherit = 'hr.personnel.requisition'

    ticket_id = fields.Many2one(
        'helpdesk.ticket', string='Ticket de Mesa de ayuda', readonly=True, copy=False,
        index='btree_not_null')
    requester_name = fields.Char(string='Nombre de quien radica', copy=False)
    requester_email = fields.Char(string='Correo de quien radica', copy=False)
    requester_document = fields.Char(string='Documento de quien radica', copy=False)
    survey_user_input_id = fields.Many2one(
        'survey.user_input', string='Respuesta del formulario', readonly=True, copy=False)
    extra_info = fields.Html(
        string='Información adicional', readonly=True, copy=False,
        help='Preguntas del formulario que no tienen un campo propio en la requisición.')

    # -------------------------------------------------------------------------
    # Flujo
    # -------------------------------------------------------------------------

    def _check_submit(self):
        """RN-24: una requisición de Mesa de ayuda la envía solo RH, con el
        empleado solicitante identificado."""
        self.ensure_one()
        if self.origin == 'helpdesk':
            if not self._is_requisition_manager():
                raise UserError(_('Solo Recursos Humanos envía a aprobación una requisición radicada '
                                  'por Mesa de ayuda.'))
            requester = self.sudo().requester_employee_id
            if not requester or not requester.active:
                raise UserError(_('Identifique al empleado solicitante antes de enviar.'))
        return super()._check_submit()

    def _get_submit_comment(self):
        self.ensure_one()
        if self.origin == 'helpdesk' and self.ticket_id:
            return _('Radicada por Mesa de ayuda, ticket #%(ticket)s, enviada por %(user)s',
                     ticket=self.ticket_id.sudo().ticket_ref or self.ticket_id.id, user=self.env.user.name)
        return super()._get_submit_comment()

    def write(self, vals):
        previous_states = {requisition.id: requisition.state for requisition in self} if 'state' in vals else {}
        res = super().write(vals)
        if previous_states:
            for requisition in self.filtered('ticket_id'):
                if previous_states[requisition.id] != requisition.state:
                    requisition._sync_ticket(previous_states[requisition.id])
        return res

    # -------------------------------------------------------------------------
    # Ticket
    # -------------------------------------------------------------------------

    def _get_ticket_message(self, previous_state=None):
        """Mensaje al solicitante por estado. No incluye el salario ni datos de candidatos."""
        self.ensure_one()
        name = escape(self.name)
        if self.state == 'draft' and previous_state is None:
            return Markup(_('Recibimos su requisición de personal. Quedó radicada con el número <b>%s</b> '
                            'y Recursos Humanos la revisará.')) % name
        if self.state == 'draft' and previous_state in ('to_approve_hr', 'to_approve_final'):
            return Markup(_('La requisición <b>%(name)s</b> fue devuelta para ajustes.<br/>Motivo: %(reason)s<br/>'
                            'Responda a este mensaje con la información a corregir.')) % {
                'name': name, 'reason': escape(self.reject_reason or '')}
        if self.state == 'to_approve_hr':
            return Markup(_('La requisición <b>%s</b> fue enviada a aprobación.')) % name
        if self.state == 'recruiting':
            return Markup(_('La requisición <b>%s</b> fue aprobada y la vacante quedó abierta en '
                            'Reclutamiento.')) % name
        if self.state == 'done':
            body = Markup(_('La requisición <b>%s</b> quedó cubierta.')) % name
            if self.final_start_date:
                body += Markup('<br/>') + escape(_('Fecha de ingreso definitiva: %s',
                                                   fields.Date.to_string(self.final_start_date)))
            return body
        if self.state == 'rejected':
            return Markup(_('La requisición <b>%(name)s</b> fue rechazada.<br/>Motivo: %(reason)s')) % {
                'name': name, 'reason': escape(self.reject_reason or '')}
        if self.state == 'cancel':
            return Markup(_('La requisición <b>%s</b> fue cancelada.')) % name
        return False

    def _sync_ticket(self, previous_state=None):
        """Mueve el ticket a la etapa configurada para el estado y notifica al solicitante."""
        for requisition in self.sudo():
            ticket = requisition.ticket_id
            if not ticket:
                continue
            if requisition.state == 'done':
                requisition._update_final_start_date()
            stage = ticket.team_id._get_requisition_ticket_stage(requisition.state)
            if stage and ticket.stage_id != stage:
                ticket.stage_id = stage
            body = requisition._get_ticket_message(previous_state)
            if body:
                ticket.message_post(
                    body=body,
                    message_type='comment',
                    subtype_xmlid='mail.mt_comment',
                    partner_ids=ticket.partner_id.ids,
                )

    def action_view_ticket(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'helpdesk.ticket',
            'res_id': self.ticket_id.id,
            'view_mode': 'form',
        }

    def action_view_survey_answer(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'survey.user_input',
            'res_id': self.survey_user_input_id.id,
            'view_mode': 'form',
        }
