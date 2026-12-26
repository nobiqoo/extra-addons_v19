# -*- coding: utf-8 -*-
from odoo import fields, models

from .hr_personnel_requisition import STATES


class HelpdeskTicket(models.Model):
    _inherit = 'helpdesk.ticket'

    requisition_id = fields.Many2one(
        'hr.personnel.requisition', string='Requisición de personal', readonly=True, copy=False,
        index='btree_not_null')
    requester_to_verify = fields.Boolean(
        string='Solicitante por verificar', copy=False,
        help='El documento o el correo de quien radicó no corresponde a un empleado activo: '
             'Recursos Humanos debe identificar al empleado solicitante en la requisición.')

    def action_view_requisition(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.personnel.requisition',
            'res_id': self.requisition_id.id,
            'view_mode': 'form',
        }


class HelpdeskTeam(models.Model):
    _inherit = 'helpdesk.team'

    use_personnel_requisition = fields.Boolean(
        string='Requisiciones de personal',
        help='El equipo recibe requisiciones de personal radicadas con el formulario de Encuestas.')
    requisition_stage_map_ids = fields.One2many(
        'hr.requisition.ticket.stage', 'team_id', string='Etapas por estado de la requisición')

    def _get_requisition_ticket_stage(self, state):
        self.ensure_one()
        return self.requisition_stage_map_ids.filtered(lambda line: line.state == state)[:1].stage_id


class HrRequisitionTicketStage(models.Model):
    _name = 'hr.requisition.ticket.stage'
    _description = 'Etapa del ticket según el estado de la requisición'
    _order = 'team_id, id'

    team_id = fields.Many2one('helpdesk.team', string='Equipo', required=True, ondelete='cascade', index=True)
    state = fields.Selection(STATES, string='Estado de la requisición', required=True)
    stage_id = fields.Many2one(
        'helpdesk.stage', string='Etapa del ticket', required=True, ondelete='cascade',
        domain="[('team_ids', 'in', team_id)]")

    _team_state_uniq = models.Constraint(
        'UNIQUE (team_id, state)',
        'Cada estado de la requisición se asigna a una sola etapa del ticket.',
    )
