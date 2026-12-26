# -*- coding: utf-8 -*-
from datetime import timedelta

from odoo import api, fields, models, _

from .hse_work_center import RISK_CLASS

# Las ausencias vienen de la nómina colombiana (hr_payroll_co), que define su propio hr.leave
# (incompatible con hr_holidays). Estados en los que la ausencia ya está aprobada:
LEAVE_VALID_STATES = ('validated', 'paid')

# Clase para SST sugerida según el tipo de la categoría de ausencia de la nómina
CATEGORY_ABSENCE_CLASS = {
    'SICKNESS': 'common_illness',
    'AT_EP': 'work_accident',
}


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    hse_work_center_id = fields.Many2one('hse.work.center', 'Centro de trabajo', groups='hr.group_hr_user')
    hse_risk_class = fields.Selection(RISK_CLASS, 'Clase de riesgo', compute='_compute_hse_from_center',
                                      store=True, readonly=False, groups='hr.group_hr_user')
    hse_arl_id = fields.Many2one('res.partner', 'ARL', compute='_compute_hse_from_center', store=True,
                                 readonly=False, domain=[('hse_is_arl', '=', True)], groups='hr.group_hr_user')
    hse_high_risk_pension = fields.Boolean(
        'Alto riesgo con pensión especial', groups='hr.group_hr_user',
        help='Trabajador dedicado en forma permanente a actividades de alto riesgo (estándar 1.1.5).')
    hse_certification_ids = fields.One2many('hse.employee.certification', 'employee_id',
                                            'Certificaciones SST', groups='hr.group_hr_user')
    hse_medical_exam_ids = fields.One2many('hse.medical.exam', 'employee_id', 'Evaluaciones médicas',
                                           groups='hseq_colombia.group_hse_medical')

    @api.depends('hse_work_center_id')
    def _compute_hse_from_center(self):
        for rec in self.filtered('hse_work_center_id'):
            rec.hse_risk_class = rec.hse_work_center_id.risk_class
            rec.hse_arl_id = rec.hse_work_center_id.arl_id

    def _hse_latest_medical_exam(self):
        """Último concepto médico emitido (sudo: se usa en validaciones, no se muestra el detalle)."""
        self.ensure_one()
        return self.env['hse.medical.exam'].sudo().search([
            ('employee_id', '=', self.id), ('state', '=', 'done'), ('concept', '!=', False),
        ], order='done_date desc, id desc', limit=1)


class HrLeaveType(models.Model):
    _inherit = 'hr.leave.type'

    hse_absence_class = fields.Selection([
        ('common_illness', 'Incapacidad por enfermedad general'),
        ('work_accident', 'Incapacidad por accidente de trabajo'),
        ('occupational_disease', 'Incapacidad por enfermedad laboral'),
        ('other', 'Otra ausencia'),
    ], string='Clase para SST', compute='_compute_hse_absence_class', store=True, readonly=False,
        help='Las incapacidades se usan en el indicador de ausentismo por causa médica y en los '
             'días de incapacidad de los accidentes de trabajo. Se sugiere según el tipo; en las '
             'categorías de accidente de trabajo / enfermedad profesional elija la que corresponda.')
    hse_post_exam_min_days = fields.Integer(
        'Exigir evaluación post-incapacidad desde (días)',
        help='Si la ausencia (con sus prórrogas) dura al menos este número de días, se programa una '
             'evaluación médica post-incapacidad al terminar. 0 = no se programa. Defínalo con el '
             'médico laboral.')

    @api.depends('category_type')
    def _compute_hse_absence_class(self):
        for rec in self:
            rec.hse_absence_class = CATEGORY_ABSENCE_CLASS.get(rec.category_type, 'other')


class HrLeave(models.Model):
    _inherit = 'hr.leave'

    hse_incident_id = fields.Many2one('safety.incident', 'Evento SST relacionado',
                                      domain=[('hse_event_class', 'in', ('work_accident', 'occupational_disease'))])
    hse_post_exam_id = fields.Many2one('hse.medical.exam', 'Evaluación post-incapacidad', readonly=True,
                                       copy=False)

    def _hse_calendar_days(self):
        """Días calendario de la ausencia (las incapacidades incluyen fines de semana y festivos)."""
        self.ensure_one()
        if not self.date_start or not self.date_end:
            return 0
        return (self.date_end - self.date_start).days + 1

    @api.model
    def _cron_hse_post_incapacity_exams(self):
        today = fields.Date.context_today(self)
        leaves = self.sudo().search([
            ('state', 'in', LEAVE_VALID_STATES),
            ('leave_type_id.hse_post_exam_min_days', '>', 0),
            ('hse_post_exam_id', '=', False),
            ('date_end', '<', today),
            ('date_end', '>=', today - timedelta(days=60)),
        ])
        Exam = self.env['hse.medical.exam'].sudo()
        for leave in leaves:
            # Con prórroga, la evaluación se programa al terminar la última
            if self.sudo().search_count([('extension_id', '=', leave.id), ('state', 'in', LEAVE_VALID_STATES)]):
                continue
            days, previous = leave._hse_calendar_days(), leave.extension_id
            while previous and previous != leave:
                days += previous._hse_calendar_days()
                previous = previous.extension_id
            if days < leave.leave_type_id.hse_post_exam_min_days:
                continue
            employee = leave.employee_id or leave.contract_id.employee_id
            if not employee:
                continue
            exam = Exam.create({
                'employee_id': employee.id,
                'exam_type': 'post_incapacity',
                'date': max(leave.date_end + timedelta(days=1), today),
                'origin_leave_id': leave.id,
            })
            leave.hse_post_exam_id = exam
