# -*- coding: utf-8 -*-
from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    reservation_reminder = fields.Boolean(
        string="Aviso de productos reservados",
        config_parameter='stock_report.reservation_reminder_enabled')
    reservation_reminder_days = fields.Integer(
        string="Días reservado antes del primer aviso", default=1,
        config_parameter='stock_report.reservation_reminder_days')
    reservation_reminder_interval = fields.Integer(
        string="Repetir aviso cada (días)", default=7,
        config_parameter='stock_report.reservation_reminder_interval',
        help="0 para enviar un solo aviso por pedido.")
