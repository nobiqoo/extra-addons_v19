# -*- coding: utf-8 -*-
from odoo import fields, models


class HrHourLeaveType(models.Model):
    _inherit = 'hr.hour.leave.type'

    allow_in_website = fields.Boolean(
        string='Disponible en Sitio Web',
        default=True,
    )
    enable_approval_flow = fields.Boolean(
        string='Habilitar flujo de aprobación',
        help='Habilita los botones y correos del flujo de aprobación (mentor y usuarios de nómina).',
    )
    enable_button_notify = fields.Boolean(
        string='Habilitar botón para notificación manual',
        help='Muestra el botón "Notificar aprobación" cuando la ausencia está validada.',
    )
