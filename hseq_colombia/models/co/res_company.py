# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    hse_permit_require_medical = fields.Boolean(
        'Exigir concepto médico vigente en permisos de alto riesgo', default=True)
    hse_permit_require_certifications = fields.Boolean(
        'Exigir certificaciones vigentes en permisos de alto riesgo', default=True)
    hse_responsible_id = fields.Many2one('hr.employee', 'Responsable del SG-SST')
    hse_responsible_course_ok = fields.Boolean('Responsable con curso 50/20 h vigente',
                                               compute='_compute_hse_responsible_course')
    hse_max_driving_hours = fields.Float('Máximo de horas de conducción por jornada', default=10,
                                         help='Programa de prevención de la fatiga (PESV, paso 8).')
    hse_sds_review_years = fields.Integer('Revisar las FDS cada (años)', default=5,
                                          help='Antigüedad máxima aceptada para la fecha de revisión de la FDS.')
    hse_block_contractor_payments = fields.Boolean(
        'Bloquear facturas y pagos de contratistas con pendientes SST', default=True)

    def _compute_hse_responsible_course(self):
        ctype = self.env.ref('hseq_colombia.cert_type_curso_50h', raise_if_not_found=False)
        Cert = self.env['hse.employee.certification'].sudo()
        today = fields.Date.context_today(self)
        for rec in self:
            rec.hse_responsible_course_ok = bool(ctype and rec.hse_responsible_id and Cert._employee_has_valid(
                rec.hse_responsible_id, ctype, today))
