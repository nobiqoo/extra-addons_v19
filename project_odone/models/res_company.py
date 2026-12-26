# -*- coding: utf-8 -*-

from odoo import models, fields, _, api
from odoo.exceptions import ValidationError


class ResComapy(models.Model):
    _inherit = 'res.company'

    telegram_task_bot_token = fields.Char(
        string='Telegram Task Bot Token'
    )
    telegram_task_chat_id = fields.Char(
        string='Telegram Task Chat ID'
    )
    telegram_notify_task = fields.Boolean(
        string='Notificar tareas por Telegram'
    )
    user_telegram_task_notify_id = fields.Many2one(
        comodel_name='res.users',
        string='Usuario a notificar por Telegram'
    )
    project_auto_phases = fields.Boolean(
        string='Crear fases en proyectos nuevos',
        default=True,
    )
    planning_support_reserve = fields.Float(
        string='Reserva para soporte (%)',
        help='Porcentaje de la capacidad de cada consultor que se reserva para soporte y no se planifica.',
    )
    timesheet_registration_threshold = fields.Float(
        string='Mínimo de horas registradas (%)',
        default=90.0,
        help='Porcentaje de la capacidad neta semanal que el consultor debe registrar antes del lunes a las 10:00.',
    )
    pmo_summary_user_ids = fields.Many2many(
        comodel_name='res.users',
        relation='res_company_pmo_summary_user_rel',
        string='Destinatarios del resumen semanal',
        help='Gerencia: reciben el lunes todas las cifras fuera de meta. Cada gerente de proyecto '
             'y jefe directo recibe además las de sus proyectos y su equipo.',
    )
    planning_overload_threshold = fields.Float(
        string='Umbral de sobrecarga (%)',
        default=100.0,
    )
    planning_score_seniority_weight = fields.Float(
        string='Peso seniority (ws)',
    )
    planning_score_continuity_weight = fields.Float(
        string='Peso continuidad en el proyecto (wc)',
    )
    planning_score_cost_weight = fields.Float(
        string='Peso costo/hora (wk)',
    )

    def _check_telegram_configuration(self):
        for record in self:
            if record.telegram_notify_task and record.telegram_task_bot_token and record.telegram_task_chat_id and record.user_telegram_task_notify_id:
                return True
        return False
