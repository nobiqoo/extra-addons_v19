# -*- coding: utf-8 -*-

from odoo import models, fields, _


class ProjectTaskType(models.Model):
    _inherit = 'project.task.type'

    stage_type = fields.Selection(
        selection=[
            ('by_planned', 'Por planificar'),
            ('planned', 'Planificado'),
            ('returned', 'Devuelto'),
            ('progress', 'Progreso'),
            ('test', 'Pruebas'),
            ('done', 'Terminado'),
            ('production', 'Producción'),
        ],
        string='Tipo de Etapa',
        required=False,
    )
    allow_load_template = fields.Boolean(
        string='Permitir cargar plantilla de proyecto',
        default=False,
        help='Cuando está marcado, permite cargar una plantilla en la descripción de las tareas en esta etapa.',
    )
    enable_satisfaction_survey = fields.Boolean(
        string='Habilitar encuesta de satisfacción del desarrollo',
        default=False,
        help='Cuando está marcado, permite que el consultor responda la encuesta de satisfacción desde las tareas en esta etapa.',
    )
