# -*- coding: utf-8 -*-

from odoo import models, fields, api, _


class HelpdeskStage(models.Model):
    _inherit = 'helpdesk.stage'

    required_field_ids = fields.Many2many(
        'ir.model.fields', 
        string='Campos obligatorios', 
        help='Campos que deben completarse antes de mover un ticket a esta etapa.',
        domain=[('model', '=', 'helpdesk.ticket')]
    )