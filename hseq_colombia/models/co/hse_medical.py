# -*- coding: utf-8 -*-
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

EXAM_TYPES = [
    ('pre_employment', 'Preingreso'),
    ('periodic', 'Periódica'),
    ('exit', 'Egreso'),
    ('post_incapacity', 'Post-incapacidad'),
    ('return_to_work', 'Retorno laboral'),
    ('follow_up', 'Seguimiento o control'),
]


class HseJobProfile(models.Model):
    """Profesiograma por cargo."""
    _name = 'hse.job.profile'
    _description = 'Profesiograma'
    _order = 'job_id'
    _check_company_auto = True

    job_id = fields.Many2one('hr.job', 'Cargo', required=True, check_company=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    hazards_summary = fields.Text('Peligros a los que se expone el cargo')
    periodic_exam_months = fields.Integer('Periodicidad de la evaluación periódica (meses)',
                                          help='Defínala con el médico según los peligros del cargo.')
    exam_line_ids = fields.One2many('hse.job.profile.exam', 'profile_id', 'Exámenes y pruebas')
    certification_type_ids = fields.Many2many('hse.certification.type', string='Certificaciones requeridas')
    ppe_ids = fields.Many2many('safety.ppe', string='EPP del cargo')
    high_risk_tasks = fields.Boolean('Realiza tareas de alto riesgo')
    notes = fields.Text('Observaciones del médico')

    _job_uniq = models.Constraint('unique(job_id, company_id)', 'Ya existe un profesiograma para este cargo.')

    @api.depends('job_id')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = _('Profesiograma: %s', rec.job_id.name) if rec.job_id else ''


class HseJobProfileExam(models.Model):
    _name = 'hse.job.profile.exam'
    _description = 'Examen del profesiograma'
    _order = 'exam_type, name'

    profile_id = fields.Many2one('hse.job.profile', required=True, ondelete='cascade', string='Profesiograma')
    exam_type = fields.Selection(EXAM_TYPES, 'Evaluación', required=True)
    name = fields.Char('Examen o prueba complementaria', required=True)


class HseMedicalExam(models.Model):
    """Evaluación médica ocupacional (Res. 1843 de 2025).

    Solo se guarda el concepto, las restricciones y las recomendaciones que
    la IPS entrega al empleador. La historia clínica ocupacional la custodia
    el prestador y no se registra aquí.
    """
    _name = 'hse.medical.exam'
    _description = 'Evaluación médica ocupacional'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True, index=True, tracking=True)
    company_id = fields.Many2one(related='employee_id.company_id', store=True, string='Compañía')
    job_id = fields.Many2one('hr.job', 'Cargo', compute='_compute_job', store=True, readonly=False)
    exam_type = fields.Selection(EXAM_TYPES, 'Tipo de evaluación', required=True, tracking=True)
    date = fields.Date('Fecha programada', required=True, default=fields.Date.context_today)
    done_date = fields.Date('Fecha de realización', tracking=True)
    ips_id = fields.Many2one('res.partner', 'IPS / médico', domain=[('hse_is_ips', '=', True)])
    concept = fields.Selection([
        ('fit', 'Apto'),
        ('fit_restrictions', 'Apto con restricciones'),
        ('postponed', 'Aplazado'),
        ('unfit', 'No apto'),
    ], string='Concepto', tracking=True)
    restrictions = fields.Text('Restricciones')
    recommendations = fields.Text('Recomendaciones')
    restriction_end_date = fields.Date('Restricciones hasta')
    worker_informed = fields.Boolean('Resultados comunicados al trabajador')
    next_exam_date = fields.Date('Próxima evaluación periódica', compute='_compute_next_exam_date',
                                 store=True, readonly=False)
    certificate = fields.Binary('Certificado de aptitud', attachment=True)
    certificate_name = fields.Char('Nombre del certificado')
    origin_leave_id = fields.Many2one('hr.leave', 'Ausencia de origen', readonly=True)
    state = fields.Selection([
        ('scheduled', 'Programada'), ('done', 'Realizada'), ('cancelled', 'Cancelada'),
    ], string='Estado', default='scheduled', required=True, tracking=True)

    @api.depends('employee_id')
    def _compute_job(self):
        for rec in self:
            rec.job_id = rec.employee_id.job_id

    @api.depends('done_date', 'exam_type', 'job_id')
    def _compute_next_exam_date(self):
        Profile = self.env['hse.job.profile']
        for rec in self:
            months = 0
            if rec.job_id and rec.done_date and rec.exam_type in ('pre_employment', 'periodic'):
                months = Profile.search([('job_id', '=', rec.job_id.id)], limit=1).periodic_exam_months
            rec.next_exam_date = rec.done_date + relativedelta(months=months) if months else False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('hse.medical.exam') or '/'
        return super().create(vals_list)

    def action_done(self):
        for rec in self:
            if not rec.concept:
                raise UserError(_('Registre el concepto de la evaluación %s.', rec.name))
            if rec.concept == 'fit_restrictions' and not rec.restrictions:
                raise UserError(_('Detalle las restricciones de la evaluación %s.', rec.name))
        self.write({'state': 'done', 'done_date': fields.Date.context_today(self)})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.write({'state': 'scheduled'})

    @api.model
    def _cron_schedule_periodic(self):
        """Programa la evaluación periódica 30 días antes de su fecha."""
        limit = fields.Date.context_today(self) + timedelta(days=30)
        due = self.search([('state', '=', 'done'), ('next_exam_date', '!=', False),
                           ('next_exam_date', '<=', limit)])
        for exam in due:
            if exam.employee_id.active is False:
                continue
            pending = self.search_count([
                ('employee_id', '=', exam.employee_id.id), ('exam_type', '=', 'periodic'),
                ('state', '=', 'scheduled')])
            newer = self.search_count([
                ('employee_id', '=', exam.employee_id.id), ('state', '=', 'done'),
                ('done_date', '>', exam.done_date)])
            if not pending and not newer:
                self.create({'employee_id': exam.employee_id.id, 'exam_type': 'periodic',
                             'date': exam.next_exam_date})
