# -*- coding: utf-8 -*-

from odoo import models, fields, api, _
from odoo.exceptions import UserError, ValidationError

class HelpdeskTicket(models.Model):
    _inherit = 'helpdesk.ticket'

    escalated_to = fields.Many2one('res.users', 
            string='Escalado a', 
            help='El desarrollador o consultor al que se ha escalado este ticket.',
            tracking=True)

    solution = fields.Text(string='Solución', 
            help='Descripción de la solución aplicada para resolver el ticket.')
    time_allocation = fields.Selection([
            ('customer', 'Cliente'),
            ('internal', 'Interno')],
            string='Asignación del tiempo',
            help='Clasifique el origen del ticket: Si se debe a acciones del cliente (solicitudes, errores o mal manejo) '
            'o si se debe a acciones internas (errores del sistema, configuraciones incorrectas, etc.).')
    customer_priority = fields.Integer(
        related='partner_id.customer_priority', store=True,
        string='Prioridad de cliente',
        help='Prioridad del cliente asociado a este ticket.')
    priority_value = fields.Integer(
        compute='_compute_priority_value', store=True,
        string='Valor numérico de prioridad',
        help='Valor entero (0-3) equivalente a la selección de "Prioridad". '
             'Se expone para uso en dashboard')

    @api.depends('priority')
    def _compute_priority_value(self):
        for ticket in self:
            ticket.priority_value = int(ticket.priority or '0')
    
    def _check_ticket_has_empty_fields(self):
        self.ensure_one()
        error_msg = False
        field_ids = self.sudo().stage_id.required_field_ids
        field_names = [x.name for x in field_ids]
        values = self.read(field_names)[0]
        empty_fields = ['- ' + f.field_description for f in field_ids if not values.get(f.name)]
        empty_fields_str = '\n'.join(empty_fields)
        if empty_fields:
            error_msg = _(
                'El ticket "%(ticket)s" no se puede mover a la etapa "%(stage)s"\n\n'
                'Los siguientes campos son obligatorios: \n%(fields)s',
                ticket=self.display_name,
                stage=self.stage_id.name,
                fields=empty_fields_str
            )
        return error_msg


    def _validate_stage_required_fields_msg(self):
        error_msg = []
        for record in self:
            msg = record._check_ticket_has_empty_fields()
            if msg:
                error_msg.append(msg)
        return error_msg
    
    @api.constrains('stage_id')
    def _validate_stage_required_fields(self):
        msg = self._validate_stage_required_fields_msg()
        if msg:
            msg = '\n'.join(msg)
            raise UserError(msg)
