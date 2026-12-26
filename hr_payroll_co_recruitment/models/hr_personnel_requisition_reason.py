# -*- coding: utf-8 -*-
from odoo import fields, models

# Comportamiento que el flujo aplica según el motivo (reglas de reemplazo,
# cargo nuevo, etc.). Los motivos que crea el cliente usan "Otro".
REASON_BEHAVIORS = [
    ('replacement', 'Reemplazo'),
    ('new_position', 'Cargo nuevo'),
    ('headcount_increase', 'Incremento de planta'),
    ('other', 'Otro'),
]


class HrPersonnelRequisitionReason(models.Model):
    _name = 'hr.personnel.requisition.reason'
    _description = 'Motivo de requisición de personal'
    _order = 'sequence, id'

    name = fields.Char(string='Motivo', required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    behavior = fields.Selection(
        REASON_BEHAVIORS, string='Comportamiento', required=True, default='other',
        help='Reemplazo: exige el empleado a reemplazar y una sola persona.\n'
             'Cargo nuevo: se indica el nombre del cargo y se crea el puesto al aprobar.\n'
             'Incremento de planta y Otro: se elige un cargo existente.')
    requires_detail = fields.Boolean(
        string='Exige justificación',
        help='La requisición no se envía a aprobación sin la justificación.')
    company_id = fields.Many2one('res.company', string='Compañía')
