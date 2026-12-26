# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError

CYCLES = [('plan', 'Planear'), ('do', 'Hacer'), ('check', 'Verificar'), ('act', 'Actuar')]
GROUPS = [('7', '7 estándares (art. 3)'), ('21', '21 estándares (art. 9)'), ('60', '60 estándares (art. 16 y 27)')]
GROUP_NOTE = {
    '7': 'No exigido para 7 estándares (Res. 0312, art. 3).',
    '21': 'No exigido para 21 estándares (Res. 0312, art. 9).',
}


class HseStandard(models.Model):
    """Ítem de la tabla de valores de la Res. 0312 de 2019 (art. 27)."""
    _name = 'hse.standard'
    _description = 'Estándar mínimo del SG-SST'
    _order = 'sequence, code'

    code = fields.Char('Ítem', required=True)
    name = fields.Char('Estándar', required=True)
    sequence = fields.Integer(default=10, string='Secuencia')
    cycle = fields.Selection(CYCLES, 'Ciclo', required=True)
    group_name = fields.Char('Agrupación')
    weight = fields.Float('Peso (%)', digits=(5, 2), required=True)
    applies_7 = fields.Boolean('Aplica en 7 estándares')
    applies_21 = fields.Boolean('Aplica en 21 estándares')
    verification = fields.Text('Modo de verificación')

    _code_uniq = models.Constraint('unique(code)', 'El ítem del estándar debe ser único.')

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s %s' % (rec.code or '', rec.name or '')

    def applies_to(self, group):
        self.ensure_one()
        return group == '60' or (group == '21' and self.applies_21) or (group == '7' and self.applies_7)


class HseSelfAssessment(models.Model):
    _name = 'hse.self.assessment'
    _description = 'Autoevaluación de estándares mínimos'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'year desc, id desc'
    _check_company_auto = True

    name = fields.Char('Nombre', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    year = fields.Integer('Año evaluado', required=True,
                          default=lambda self: fields.Date.context_today(self).year)
    date = fields.Date('Fecha de la autoevaluación', required=True, default=fields.Date.context_today)
    responsible_id = fields.Many2one('res.users', 'Responsable', default=lambda self: self.env.user)
    worker_count = fields.Integer('N.º de trabajadores', required=True,
                                  default=lambda self: self.env['hr.employee'].search_count(
                                      [('company_id', '=', self.env.company.id)]))
    risk_class = fields.Selection([('1', 'I'), ('2', 'II'), ('3', 'III'), ('4', 'IV'), ('5', 'V')],
                                  'Clase de riesgo más alta', required=True,
                                  default=lambda self: self._default_risk_class())
    standard_group = fields.Selection(GROUPS, 'Estándares que aplican', compute='_compute_standard_group',
                                      store=True, readonly=False, tracking=True)
    line_ids = fields.One2many('hse.self.assessment.line', 'assessment_id', 'Ítems')
    score = fields.Float('Puntaje (%)', compute='_compute_score', store=True, digits=(5, 2), tracking=True)
    valuation = fields.Selection([
        ('critical', 'Crítico'), ('moderate', 'Moderadamente aceptable'), ('acceptable', 'Aceptable'),
    ], string='Valoración', compute='_compute_score', store=True, tracking=True)
    valuation_note = fields.Char('Qué exige', compute='_compute_score', store=True)
    pending_count = fields.Integer('Ítems sin evaluar', compute='_compute_score', store=True)
    action_ids = fields.One2many('safety.action', 'hse_assessment_id', 'Plan de mejoramiento')
    state = fields.Selection([('draft', 'En curso'), ('done', 'Cerrada')], default='draft',
                             required=True, tracking=True, string='Estado')

    _year_uniq = models.Constraint('unique(company_id, year)', 'Ya existe la autoevaluación de ese año.')

    @api.model
    def _default_risk_class(self):
        centers = self.env['hse.work.center'].search([('company_id', '=', self.env.company.id)])
        return max(centers.mapped('risk_class') or ['1'])

    @api.depends('year')
    def _compute_name(self):
        for rec in self:
            rec.name = _('Autoevaluación de estándares mínimos %s', rec.year)

    @api.depends('worker_count', 'risk_class')
    def _compute_standard_group(self):
        for rec in self:
            if rec.risk_class in ('4', '5') or rec.worker_count > 50:
                rec.standard_group = '60'
            elif rec.worker_count <= 10:
                rec.standard_group = '7'
            else:
                rec.standard_group = '21'

    @api.depends('line_ids.score', 'line_ids.result')
    def _compute_score(self):
        notes = {
            'critical': _('Plan de mejoramiento inmediato y reporte de avances a la ARL en máximo 3 meses.'),
            'moderate': _('Plan de mejoramiento y reporte de avances a la ARL en máximo 6 meses.'),
            'acceptable': _('Mantener la calificación e incluir las mejoras en el plan anual de trabajo.'),
        }
        for rec in self:
            score = sum(rec.line_ids.mapped('score'))
            rec.score = score
            rec.pending_count = len(rec.line_ids.filtered(lambda l: not l.result))
            if not rec.line_ids:
                rec.valuation = False
            elif score < 60:
                rec.valuation = 'critical'
            elif score <= 85:
                rec.valuation = 'moderate'
            else:
                rec.valuation = 'acceptable'
            rec.valuation_note = notes.get(rec.valuation, False)

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records._load_standards()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'standard_group' in vals or 'worker_count' in vals or 'risk_class' in vals:
            self._apply_group()
        return res

    def _load_standards(self):
        standards = self.env['hse.standard'].search([])
        for rec in self:
            existing = rec.line_ids.mapped('standard_id')
            rec.line_ids = [(0, 0, {'standard_id': s.id}) for s in standards - existing]
            rec._apply_group()

    def _apply_group(self):
        """Marca 'no aplica' (con su justificación) los ítems que la norma no exige al grupo."""
        for rec in self:
            for line in rec.line_ids:
                applies = line.standard_id.applies_to(rec.standard_group)
                if not applies:
                    line.write({'result': 'not_applicable', 'excluded_by_group': True,
                                'justification': GROUP_NOTE.get(rec.standard_group)})
                elif line.excluded_by_group:
                    line.write({'result': False, 'excluded_by_group': False, 'justification': False})

    def action_done(self):
        for rec in self:
            if rec.pending_count:
                raise UserError(_('Hay %s ítems sin evaluar.', rec.pending_count))
            missing = rec.line_ids.filtered(lambda l: l.result == 'not_applicable' and not l.justification)
            if missing:
                raise UserError(_('Justifique los ítems marcados como "no aplica": %s',
                                  ', '.join(missing.mapped('standard_id.code'))))
        self.write({'state': 'done'})

    def action_reopen(self):
        self.write({'state': 'draft'})

    def action_generate_improvement_plan(self):
        Action = self.env['safety.action']
        created = Action
        for rec in self:
            for line in rec.line_ids.filtered(lambda l: l.result == 'non_compliant' and not l.action_id):
                action = Action.create({
                    'name': _('Cumplir estándar %s: %s', line.standard_id.code, line.standard_id.name),
                    'action_type': 'corrective',
                    'priority': '2' if line.standard_id.weight >= 2 else '1',
                    'hse_assessment_id': rec.id,
                    'company_id': rec.company_id.id,
                    'notes': line.observations,
                })
                line.action_id = action
                created |= action
        if not created:
            raise UserError(_('No hay ítems que no cumplan sin acción asociada.'))
        return {
            'name': _('Plan de mejoramiento'),
            'type': 'ir.actions.act_window',
            'res_model': 'safety.action',
            'view_mode': 'list,form',
            'domain': [('id', 'in', created.ids)],
        }

    def action_add_to_annual_plan(self):
        """Lleva el plan de mejoramiento al plan anual del año siguiente (art. 26)."""
        self.ensure_one()
        Plan = self.env['hse.annual.plan']
        plan = Plan.search([('company_id', '=', self.company_id.id), ('year', '=', self.year + 1)], limit=1)
        if not plan:
            plan = Plan.create({'company_id': self.company_id.id, 'year': self.year + 1})
        lines = self.line_ids.filtered(lambda l: l.result == 'non_compliant')
        existing = plan.plan_activity_ids.mapped('standard_id')
        plan.plan_activity_ids = [(0, 0, {
            'name': _('Cumplir estándar %s: %s', l.standard_id.code, l.standard_id.name),
            'standard_id': l.standard_id.id,
            'responsible_id': l.action_id.assigned_to.id,
            'planned_date': l.action_id.due_date,
        }) for l in lines if l.standard_id not in existing]
        return {
            'type': 'ir.actions.act_window', 'res_model': 'hse.annual.plan',
            'res_id': plan.id, 'view_mode': 'form',
        }


class HseSelfAssessmentLine(models.Model):
    _name = 'hse.self.assessment.line'
    _description = 'Ítem de la autoevaluación'
    _order = 'sequence, id'

    assessment_id = fields.Many2one('hse.self.assessment', required=True, ondelete='cascade', index=True, string='Autoevaluación')
    standard_id = fields.Many2one('hse.standard', 'Estándar', required=True)
    sequence = fields.Integer(related='standard_id.sequence', store=True, string='Secuencia')
    code = fields.Char(related='standard_id.code')
    standard_name = fields.Char(related='standard_id.name', string='Estándar mínimo')
    cycle = fields.Selection(related='standard_id.cycle', store=True)
    weight = fields.Float(related='standard_id.weight')
    result = fields.Selection([
        ('compliant', 'Cumple'), ('non_compliant', 'No cumple'), ('not_applicable', 'No aplica'),
    ], string='Resultado')
    excluded_by_group = fields.Boolean('No exigido por tamaño', readonly=True)
    justification = fields.Text('Justificación de "no aplica"')
    observations = fields.Text('Evidencias / observaciones')
    attachment_ids = fields.Many2many('ir.attachment', string='Soportes')
    score = fields.Float('Calificación', compute='_compute_score', store=True, digits=(5, 2))
    action_id = fields.Many2one('safety.action', 'Acción', readonly=True)

    @api.depends('result', 'standard_id.weight')
    def _compute_score(self):
        # Art. 27: cumple o no aplica (justificado) = peso máximo; no cumple = 0
        for rec in self:
            rec.score = rec.standard_id.weight if rec.result in ('compliant', 'not_applicable') else 0.0
