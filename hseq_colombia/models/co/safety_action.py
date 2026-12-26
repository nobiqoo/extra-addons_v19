# -*- coding: utf-8 -*-
from odoo import fields, models


class SafetyAction(models.Model):
    _inherit = 'safety.action'

    hse_assessment_id = fields.Many2one('hse.self.assessment', 'Autoevaluación de estándares',
                                        ondelete='cascade', index=True)
    hse_meeting_id = fields.Many2one('hse.committee.meeting', 'Reunión de comité', ondelete='set null')
    hse_hazard_line_id = fields.Many2one('hse.hazard.matrix.line', 'Peligro (GTC 45)', ondelete='set null')
    hse_audit_id = fields.Many2one('hse.audit', 'Auditoría', ondelete='cascade', index=True)
    hse_review_id = fields.Many2one('hse.management.review', 'Revisión por la dirección', ondelete='cascade',
                                    index=True)

    hse_change_id = fields.Many2one('hse.change.request', 'Gestión del cambio', ondelete='cascade', index=True)
    hse_sve_program_id = fields.Many2one('hse.sve.program', 'Programa de vigilancia', ondelete='set null', index=True)
    hse_pesv_plan_id = fields.Many2one('hse.pesv.plan', 'PESV', ondelete='cascade', index=True)
    hse_psychosocial_id = fields.Many2one('hse.psychosocial.evaluation', 'Batería psicosocial',
                                          ondelete='set null', index=True)
    hse_hygiene_study_id = fields.Many2one('hse.hygiene.study', 'Medición higiénica', ondelete='set null',
                                           index=True)

    def _origin_fields(self):
        return super()._origin_fields() + ['hse_assessment_id', 'hse_meeting_id', 'hse_hazard_line_id', 'hse_audit_id',
                                          'hse_review_id', 'hse_change_id', 'hse_sve_program_id', 'hse_pesv_plan_id',
                                          'hse_psychosocial_id', 'hse_hygiene_study_id']
