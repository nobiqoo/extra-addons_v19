# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .safety_incident import IMPACT, LIKELIHOOD, RISK_LEVEL, risk_level_from_score


class RiskAssessment(models.Model):
    """Evaluación de riesgos genérica (matriz 5x5).

    Para Colombia, la matriz de peligros con metodología GTC 45 está en
    la localización colombiana (hse.hazard.matrix).
    """
    _name = 'risk.assessment'
    _description = 'Evaluación de riesgo'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    title = fields.Char('Actividad evaluada', required=True, tracking=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    assessor_id = fields.Many2one('res.users', 'Evaluador', required=True,
                                  default=lambda self: self.env.user)
    department_id = fields.Many2one('hr.department', 'Departamento', check_company=True)
    location_id = fields.Many2one('safety.location', 'Sede / ubicación', check_company=True)
    activity_type = fields.Selection([
        ('routine', 'Rutinaria'), ('non_routine', 'No rutinaria'), ('emergency', 'Emergencia'),
    ], string='Tipo de actividad', required=True, default='routine')
    description = fields.Html('Descripción de la actividad')
    likelihood = fields.Selection(LIKELIHOOD, 'Probabilidad', required=True, default='3')
    impact = fields.Selection(IMPACT, 'Consecuencia', required=True, default='3')
    score = fields.Integer('Puntaje', compute='_compute_risk', store=True)
    risk_level = fields.Selection(RISK_LEVEL, 'Nivel de riesgo', compute='_compute_risk', store=True)
    residual_likelihood = fields.Selection(LIKELIHOOD, 'Probabilidad residual')
    residual_impact = fields.Selection(IMPACT, 'Consecuencia residual')
    residual_level = fields.Selection(RISK_LEVEL, 'Riesgo residual', compute='_compute_risk', store=True)
    hazard_ids = fields.One2many('risk.assessment.hazard', 'assessment_id', 'Peligros', copy=True)
    control_ids = fields.One2many('risk.assessment.control', 'assessment_id', 'Controles', copy=True)
    action_ids = fields.One2many('safety.action', 'risk_assessment_id', 'Acciones')
    permit_ids = fields.One2many('permit.to.work', 'risk_assessment_id', 'Permisos de trabajo')
    state = fields.Selection([
        ('draft', 'Borrador'), ('in_review', 'En revisión'),
        ('approved', 'Aprobada'), ('expired', 'Vencida'),
    ], string='Estado', default='draft', required=True, tracking=True, copy=False)
    approved_by = fields.Many2one('res.users', 'Aprobada por', readonly=True, copy=False)
    next_review_date = fields.Date('Próxima revisión', tracking=True)

    @api.depends('likelihood', 'impact', 'residual_likelihood', 'residual_impact')
    def _compute_risk(self):
        for rec in self:
            score = int(rec.likelihood or 0) * int(rec.impact or 0)
            rec.score = score
            rec.risk_level = risk_level_from_score(score) if score else False
            if rec.residual_likelihood and rec.residual_impact:
                rec.residual_level = risk_level_from_score(
                    int(rec.residual_likelihood) * int(rec.residual_impact))
            else:
                rec.residual_level = False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('risk.assessment') or '/'
        return super().create(vals_list)

    def action_submit_review(self):
        for rec in self:
            if not rec.hazard_ids:
                raise UserError(_('Registre al menos un peligro antes de enviar a revisión.'))
        self.write({'state': 'in_review'})

    def action_approve(self):
        self.write({'state': 'approved', 'approved_by': self.env.user.id})

    def action_reset(self):
        self.write({'state': 'draft', 'approved_by': False})

    @api.model
    def _cron_expire(self):
        today = fields.Date.context_today(self)
        self.search([('state', '=', 'approved'), ('next_review_date', '!=', False),
                     ('next_review_date', '<', today)]).write({'state': 'expired'})


class RiskAssessmentHazard(models.Model):
    _name = 'risk.assessment.hazard'
    _description = 'Peligro identificado'

    assessment_id = fields.Many2one('risk.assessment', required=True, ondelete='cascade', index=True, string='Evaluación de riesgo')
    name = fields.Char('Peligro', required=True)
    description = fields.Text('Descripción')
    risk_type = fields.Selection([
        ('physical', 'Físico'), ('chemical', 'Químico'), ('biological', 'Biológico'),
        ('biomechanical', 'Biomecánico'), ('psychosocial', 'Psicosocial'),
        ('safety', 'Condiciones de seguridad'), ('natural', 'Fenómenos naturales'),
        ('environmental', 'Ambiental'),
    ], string='Clasificación', required=True)


class RiskAssessmentControl(models.Model):
    _name = 'risk.assessment.control'
    _description = 'Control de riesgo'
    _order = 'control_type'

    assessment_id = fields.Many2one('risk.assessment', required=True, ondelete='cascade', index=True, string='Evaluación de riesgo')
    name = fields.Char('Medida de control', required=True)
    description = fields.Text('Descripción')
    control_type = fields.Selection([
        ('1_elimination', 'Eliminación'),
        ('2_substitution', 'Sustitución'),
        ('3_engineering', 'Controles de ingeniería'),
        ('4_administrative', 'Controles administrativos'),
        ('5_ppe', 'Elementos de protección personal'),
    ], string='Jerarquía', required=True)
    effectiveness = fields.Selection([
        ('high', 'Alta'), ('medium', 'Media'), ('low', 'Baja'),
    ], string='Eficacia')
    implemented = fields.Boolean('Implementado')
