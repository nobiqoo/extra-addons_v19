# -*- coding: utf-8 -*-
"""Evaluación de factores de riesgo psicosocial.

Res. 2646 de 2008 (identificación, evaluación e intervención; reserva de la
información, art. 16 y 17) y Res. 2764 de 2022, que adopta la batería de
instrumentos y deroga la Res. 2404 de 2019. Art. 3 de la Res. 2764: evaluación
anual si el nivel de riesgo es alto o muy alto y como mínimo cada dos años si
es medio o bajo, contado desde el inicio de las acciones de intervención. La
aplica un psicólogo con posgrado en SST y licencia vigente; los resultados
individuales los custodia ese profesional (grupo de acceso propio) y la
empresa solo ve el informe agregado.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

RISK_LEVELS = [('none', 'Sin riesgo o despreciable'), ('low', 'Bajo'), ('medium', 'Medio'), ('high', 'Alto'),
               ('very_high', 'Muy alto')]
RISK_ORDER = {key: i for i, (key, _label) in enumerate(RISK_LEVELS)}
INSTRUMENTS = [('intra_a', 'Intralaboral forma A'), ('intra_b', 'Intralaboral forma B'),
               ('extra', 'Extralaboral'), ('stress', 'Evaluación del estrés')]


class HsePsychosocialEvaluation(models.Model):
    _name = 'hse.psychosocial.evaluation'
    _description = 'Aplicación de la batería de riesgo psicosocial'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_start desc'
    _check_company_auto = True

    name = fields.Char('Nombre', required=True, default=lambda self: _('Batería de riesgo psicosocial'))
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    date_start = fields.Date('Inicio de la aplicación', required=True, default=fields.Date.context_today)
    date_end = fields.Date('Fin de la aplicación')
    psychologist_id = fields.Many2one('res.partner', 'Psicólogo especialista en SST', required=True)
    psychologist_license = fields.Char('Licencia en SST del psicólogo', required=True)
    instruments = fields.Char('Instrumentos aplicados', default='intra_a,intra_b,extra,stress')
    population = fields.Integer('Trabajadores convocados')
    participants = fields.Integer('Trabajadores evaluados')
    participation = fields.Float('Participación (%)', compute='_compute_participation', digits=(5, 1))
    intra_level = fields.Selection(RISK_LEVELS, 'Nivel intralaboral (total)', tracking=True)
    extra_level = fields.Selection(RISK_LEVELS, 'Nivel extralaboral (total)', tracking=True)
    stress_level = fields.Selection(RISK_LEVELS, 'Nivel de estrés', tracking=True)
    max_level = fields.Selection(RISK_LEVELS, 'Nivel más alto', compute='_compute_next', store=True)
    aggregate_ids = fields.One2many('hse.psychosocial.aggregate', 'evaluation_id', 'Resultados por dominio')
    executive_report = fields.Binary('Informe ejecutivo (agregado)', attachment=True)
    executive_report_name = fields.Char('Nombre del informe')
    intervention_start = fields.Date('Inicio de las acciones de intervención', tracking=True)
    next_evaluation_date = fields.Date('Próxima aplicación', compute='_compute_next', store=True,
                                       help='Res. 2764 de 2022, art. 3.')
    sve_program_id = fields.Many2one('hse.sve.program', 'Programa de vigilancia psicosocial',
                                     domain=[('sve_type', '=', 'psychosocial')])
    action_ids = fields.One2many('safety.action', 'hse_psychosocial_id', 'Plan de intervención')
    consent_ids = fields.One2many('hse.psychosocial.consent', 'evaluation_id', 'Consentimientos',
                                  groups='hseq_colombia.group_hse_psychosocial')
    result_ids = fields.One2many('hse.psychosocial.result', 'evaluation_id', 'Resultados individuales',
                                 groups='hseq_colombia.group_hse_psychosocial')
    state = fields.Selection([('planned', 'Planeada'), ('applying', 'En aplicación'), ('done', 'Con informe'),
                              ('cancelled', 'Cancelada')], default='planned', required=True, tracking=True,
                             string='Estado')

    @api.depends('participants', 'population')
    def _compute_participation(self):
        for rec in self:
            rec.participation = rec.participants * 100.0 / rec.population if rec.population else 0.0

    @api.depends('intra_level', 'extra_level', 'stress_level', 'intervention_start', 'date_end')
    def _compute_next(self):
        for rec in self:
            levels = [lvl for lvl in (rec.intra_level, rec.extra_level, rec.stress_level) if lvl]
            rec.max_level = max(levels, key=RISK_ORDER.get) if levels else False
            base = rec.intervention_start or rec.date_end
            if not base or not rec.max_level:
                rec.next_evaluation_date = False
            else:
                months = 12 if rec.max_level in ('high', 'very_high') else 24
                rec.next_evaluation_date = base + relativedelta(months=months)

    def action_apply(self):
        self.write({'state': 'applying'})

    def action_done(self):
        for rec in self:
            if not (rec.intra_level and rec.executive_report):
                raise UserError(_('Registre el nivel intralaboral y adjunte el informe ejecutivo.'))
        self.write({'state': 'done', 'date_end': fields.Date.context_today(self)})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    @api.model
    def _cron_next_evaluation(self):
        limit = fields.Date.context_today(self) + timedelta(days=60)
        for rec in self.search([('state', '=', 'done'), ('next_evaluation_date', '<=', limit)]):
            newer = self.search_count([('company_id', '=', rec.company_id.id), ('date_start', '>', rec.date_start)])
            if newer or rec.activity_ids:
                continue
            user = rec.company_id.hse_responsible_id.user_id or rec.create_uid
            rec.activity_schedule('mail.mail_activity_data_todo', date_deadline=rec.next_evaluation_date,
                                  summary=_('Programar la nueva aplicación de la batería psicosocial'),
                                  user_id=user.id)


class HsePsychosocialAggregate(models.Model):
    _name = 'hse.psychosocial.aggregate'
    _description = 'Resultado agregado de la batería'
    _order = 'instrument, domain'

    evaluation_id = fields.Many2one('hse.psychosocial.evaluation', required=True, ondelete='cascade',
                                    string='Aplicación')
    instrument = fields.Selection(INSTRUMENTS, 'Instrumento', required=True)
    domain = fields.Char('Dominio o dimensión', required=True)
    level = fields.Selection(RISK_LEVELS, 'Nivel', required=True)
    pct_high = fields.Float('% en riesgo alto o muy alto', digits=(5, 1))
    priority = fields.Boolean('Prioritario para intervenir', compute='_compute_priority', store=True)

    @api.depends('level')
    def _compute_priority(self):
        for rec in self:
            rec.priority = rec.level in ('high', 'very_high')


class HsePsychosocialConsent(models.Model):
    _name = 'hse.psychosocial.consent'
    _description = 'Consentimiento informado de la batería'
    _order = 'employee_id'

    evaluation_id = fields.Many2one('hse.psychosocial.evaluation', required=True, ondelete='cascade',
                                    string='Aplicación')
    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True)
    accepted = fields.Boolean('Acepta participar')
    date = fields.Date('Fecha', default=fields.Date.context_today)
    signature = fields.Binary('Firma', attachment=True)

    _uniq = models.Constraint('unique(evaluation_id, employee_id)', 'El trabajador ya tiene consentimiento.')


class HsePsychosocialResult(models.Model):
    _name = 'hse.psychosocial.result'
    _description = 'Resultado individual de la batería (reservado)'
    _order = 'employee_id'

    evaluation_id = fields.Many2one('hse.psychosocial.evaluation', required=True, ondelete='cascade',
                                    string='Aplicación')
    employee_id = fields.Many2one('hr.employee', 'Trabajador', required=True)
    form = fields.Selection([('a', 'Forma A'), ('b', 'Forma B')], 'Forma', required=True)
    intra_level = fields.Selection(RISK_LEVELS, 'Intralaboral')
    extra_level = fields.Selection(RISK_LEVELS, 'Extralaboral')
    stress_level = fields.Selection(RISK_LEVELS, 'Estrés')
    follow_up = fields.Boolean('Requiere seguimiento individual')
    notes = fields.Text('Notas del psicólogo')

    _uniq = models.Constraint('unique(evaluation_id, employee_id)', 'El trabajador ya tiene resultado.')

    @api.constrains('employee_id', 'evaluation_id')
    def _check_consent(self):
        Consent = self.env['hse.psychosocial.consent'].sudo()
        for rec in self:
            if not Consent.search_count([('evaluation_id', '=', rec.evaluation_id.id),
                                         ('employee_id', '=', rec.employee_id.id), ('accepted', '=', True)]):
                raise UserError(_('%s no tiene consentimiento informado aceptado.', rec.employee_id.name))
