# -*- coding: utf-8 -*-

from odoo import api, fields, models

from .planning_slot import ASSIGNMENT_STATE_SELECTION


class PlanningAnalysisReport(models.Model):
    _inherit = 'planning.analysis.report'

    # La búsqueda del análisis hereda de la de asignaciones, que filtra y agrupa por estos campos
    task_id = fields.Many2one(comodel_name='project.task', string='Tarea / fase', readonly=True)
    assignment_state = fields.Selection(
        selection=ASSIGNMENT_STATE_SELECTION, string='Estado de la asignación', readonly=True)

    @api.model
    def _select(self):
        return super()._select() + """,
            S.task_id AS task_id,
            S.assignment_state AS assignment_state
        """

    @api.model
    def _group_by(self):
        return super()._group_by() + """,
            S.task_id,
            S.assignment_state
        """
