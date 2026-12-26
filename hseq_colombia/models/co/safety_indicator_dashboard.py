# -*- coding: utf-8 -*-
from odoo import api, models, _


class SafetyDashboardChart(models.Model):
    _inherit = 'safety.dashboard.chart'

    @api.model
    def _allowed_models(self):
        # Sin evaluaciones médicas ni quejas de convivencia: son confidenciales.
        return super()._allowed_models() + [
            ('hse.indicator.period', _('Indicadores mínimos (Res. 0312)')),
            ('hse.hazard.matrix.line', _('Peligros (GTC 45)')),
            ('hse.self.assessment', _('Autoevaluaciones de estándares')),
            ('hse.annual.plan.activity', _('Actividades del plan anual')),
            ('hse.audit', _('Auditorías')),
            ('hse.audit.finding', _('Hallazgos de auditoría')),
            ('hse.employee.certification', _('Certificaciones de trabajadores')),
            ('hse.committee.meeting', _('Reuniones de comités')),
        ]
