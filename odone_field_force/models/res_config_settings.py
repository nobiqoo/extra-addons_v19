# -*- coding: utf-8 -*-
from odoo import fields, models

from .ff_tools import DEFAULT_POLICY_TEXT, PARAMS


class ResCompany(models.Model):
    _inherit = 'res.company'

    ff_marketing_user_id = fields.Many2one(
        'res.users', string='Responsable de Mercadeo',
        help="Recibe las órdenes de surtido de los puntos de venta que no tienen ejecutivo comercial.")


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    ff_marketing_user_id = fields.Many2one(
        related='company_id.ff_marketing_user_id', readonly=False)
    ff_default_radius_m = fields.Integer(
        string='Radio de geocerca por defecto (m)',
        config_parameter='odone_field_force.default_radius_m', default=PARAMS['default_radius_m'])
    ff_min_accuracy_m = fields.Integer(
        string='Precisión mínima del GPS (m)',
        config_parameter='odone_field_force.min_accuracy_m', default=PARAMS['min_accuracy_m'])
    ff_gps_timeout_s = fields.Integer(
        string='Espera máxima del GPS (s)',
        config_parameter='odone_field_force.gps_timeout_s', default=PARAMS['gps_timeout_s'])
    ff_max_clock_skew_min = fields.Integer(
        string='Desfase de reloj permitido (min)',
        config_parameter='odone_field_force.max_clock_skew_min', default=PARAMS['max_clock_skew_min'])
    ff_route_days_ahead = fields.Integer(
        string='Días de rutero en la app',
        config_parameter='odone_field_force.route_days_ahead', default=PARAMS['route_days_ahead'])
    ff_session_days = fields.Integer(
        string='Días de sesión sin conexión',
        config_parameter='odone_field_force.session_days', default=PARAMS['session_days'])
    ff_workday_close_hour = fields.Integer(
        string='Hora de cierre automático de jornada',
        config_parameter='odone_field_force.workday_close_hour', default=PARAMS['workday_close_hour'])
    ff_policy_version = fields.Char(
        string='Versión de la política de datos',
        config_parameter='odone_field_force.policy_version', default=PARAMS['policy_version'])
    ff_policy_text = fields.Char(
        string='Texto de la autorización',
        config_parameter='odone_field_force.policy_text', default=DEFAULT_POLICY_TEXT)
