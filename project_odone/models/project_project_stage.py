# -*- coding: utf-8 -*-

from odoo import models, fields, api


class ProjectProjectStage(models.Model):
    _inherit = 'project.project.stage'

    is_phase = fields.Boolean(
        string='Es fase del proyecto',
        compute='_compute_is_phase',
        store=True,
        readonly=False,
        help='Las etapas marcadas se crean como tareas de fase al generar las fases de un proyecto.',
    )

    take_baseline = fields.Boolean(
        string='Aprobar línea base al entrar',
        help='Cuando un proyecto con seguimiento por fases llega a esta etapa sin línea base, '
             'se congela automáticamente su cronograma.',
    )

    @api.depends('fold')
    def _compute_is_phase(self):
        for stage in self:
            stage.is_phase = not stage.fold
