# -*- coding: utf-8 -*-

from odoo import models, fields, api

from .account_analytic_line import HOUR_TYPE_SELECTION


class TimesheetsAnalysisReport(models.Model):
    _inherit = 'timesheets.analysis.report'

    # La búsqueda del análisis hereda de la de hojas de horas, que filtra y agrupa por tipo de hora
    hour_type = fields.Selection(selection=HOUR_TYPE_SELECTION, string='Tipo de hora', readonly=True)

    @api.model
    def _select(self):
        return super()._select() + """,
            A.hour_type AS hour_type
        """
