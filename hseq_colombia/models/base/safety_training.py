# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


class SafetyTraining(models.Model):
    _name = 'safety.training'
    _description = 'Capacitación de SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_start desc, id desc'
    _check_company_auto = True

    name = fields.Char('Tema', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    training_type = fields.Selection([
        ('induction', 'Inducción'),
        ('reinduction', 'Reinducción'),
        ('mandatory', 'Obligatoria'),
        ('refresher', 'Reentrenamiento'),
        ('certification', 'Certificación'),
        ('optional', 'Complementaria'),
    ], string='Tipo', required=True, default='mandatory')
    date_start = fields.Datetime('Inicio', required=True, default=fields.Datetime.now)
    date_end = fields.Datetime('Fin')
    duration = fields.Float('Duración (horas)', default=1.0)
    trainer_id = fields.Many2one('res.users', 'Capacitador interno')
    provider_id = fields.Many2one('res.partner', 'Proveedor externo')
    location = fields.Char('Lugar / modalidad')
    objectives = fields.Text('Objetivos')
    description = fields.Html('Contenido')
    max_attendees = fields.Integer('Cupo máximo', default=30)
    attendance_ids = fields.One2many('safety.training.attendance', 'training_id', 'Asistentes')
    attendee_count = fields.Integer('Inscritos', compute='_compute_counts', store=True)
    attended_count = fields.Integer('Asistieron', compute='_compute_counts', store=True)
    attendance_rate = fields.Float('% asistencia', compute='_compute_counts', store=True,
                                   aggregator='avg')
    certification_validity = fields.Integer(
        'Vigencia de la certificación (meses)',
        help='0 = no vence. Se usa para calcular la fecha de vencimiento de cada asistente aprobado.')
    state = fields.Selection([
        ('draft', 'Borrador'),
        ('scheduled', 'Programada'),
        ('done', 'Realizada'),
        ('cancelled', 'Cancelada'),
    ], string='Estado', default='draft', required=True, tracking=True, copy=False)

    @api.depends('attendance_ids.attended')
    def _compute_counts(self):
        for rec in self:
            total = len(rec.attendance_ids)
            attended = len(rec.attendance_ids.filtered('attended'))
            rec.attendee_count = total
            rec.attended_count = attended
            rec.attendance_rate = (attended / total * 100.0) if total else 0.0

    @api.constrains('date_start', 'date_end')
    def _check_dates(self):
        for rec in self:
            if rec.date_end and rec.date_end < rec.date_start:
                raise ValidationError(_('La fecha de fin debe ser posterior al inicio.'))

    @api.constrains('attendance_ids', 'max_attendees')
    def _check_capacity(self):
        for rec in self:
            if rec.max_attendees and len(rec.attendance_ids) > rec.max_attendees:
                raise ValidationError(_('Se superó el cupo máximo de %s asistentes.', rec.max_attendees))

    def action_schedule(self):
        self.filtered(lambda r: r.state == 'draft').write({'state': 'scheduled'})

    def action_done(self):
        for rec in self:
            if not rec.attendance_ids.filtered('attended'):
                raise UserError(_('Marque la asistencia antes de cerrar la capacitación %s.', rec.name))
        self.write({'state': 'done'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.write({'state': 'draft'})


class SafetyTrainingAttendance(models.Model):
    _name = 'safety.training.attendance'
    _description = 'Asistencia a capacitación'
    _order = 'employee_id'

    training_id = fields.Many2one('safety.training', 'Capacitación', required=True,
                                  ondelete='cascade', index=True)
    company_id = fields.Many2one(related='training_id.company_id', store=True, string='Compañía')
    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True)
    attended = fields.Boolean('Asistió')
    passed = fields.Boolean('Aprobó')
    score = fields.Float('Calificación')
    expiry_date = fields.Date('Vence', compute='_compute_expiry_date', store=True)
    training_date = fields.Datetime(related='training_id.date_start', store=True)
    training_state = fields.Selection(related='training_id.state', store=True)

    _employee_uniq = models.Constraint('unique(training_id, employee_id)', 'El trabajador ya está inscrito en esta capacitación.')

    @api.depends('passed', 'training_id.date_start', 'training_id.certification_validity')
    def _compute_expiry_date(self):
        for rec in self:
            months = rec.training_id.certification_validity
            if rec.passed and months and rec.training_id.date_start:
                rec.expiry_date = rec.training_id.date_start.date() + relativedelta(months=months)
            else:
                rec.expiry_date = False
