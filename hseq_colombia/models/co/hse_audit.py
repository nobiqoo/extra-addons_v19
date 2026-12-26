# -*- coding: utf-8 -*-
"""Auditoría anual del SG-SST y revisión por la alta dirección.

Decreto 1072 de 2015, art. 2.2.4.6.29 (auditoría anual planificada con el
COPASST o vigía; auditor interno independiente del área; nadie audita su
propio trabajo; resultados comunicados a los responsables), 2.2.4.6.30
(alcance mínimo, 13 aspectos) y 2.2.4.6.31 (revisión por la alta dirección,
resultados documentados y divulgados al COPASST o vigía y al responsable
del SG-SST). Estándares 6.1.2, 6.1.3, 6.1.4 y 7.1.2 de la Res. 0312 de 2019.
"""
from odoo import api, fields, models, _
from odoo.exceptions import UserError

FINDING_TYPES = [
    ('nc_major', 'No conformidad mayor'),
    ('nc_minor', 'No conformidad menor'),
    ('observation', 'Observación'),
    ('opportunity', 'Oportunidad de mejora'),
    ('strength', 'Fortaleza'),
]


class HseAuditCriterion(models.Model):
    _name = 'hse.audit.criterion'
    _description = 'Criterio de auditoría del SG-SST'
    _order = 'sequence, id'

    name = fields.Char('Aspecto a auditar', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    legal_reference = fields.Char('Referencia normativa')
    guidance = fields.Text('Qué verificar')
    active = fields.Boolean('Activo', default=True)


class HseAudit(models.Model):
    _name = 'hse.audit'
    _description = 'Auditoría del SG-SST'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'planned_date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Referencia', readonly=True, copy=False, default='/')
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    year = fields.Integer('Año auditado', required=True,
                          default=lambda self: fields.Date.context_today(self).year)
    audit_type = fields.Selection([
        ('internal', 'Interna'),
        ('external', 'Externa (firma o consultor)'),
        ('arl', 'Acompañada por la ARL'),
    ], string='Tipo', required=True, default='internal', tracking=True)
    objective = fields.Text('Objetivo')
    scope = fields.Text('Alcance', default=lambda self: _(
        'Cumplimiento del SG-SST según el Decreto 1072 de 2015 (art. 2.2.4.6.30) y los estándares '
        'mínimos de la Resolución 0312 de 2019.'))
    methodology = fields.Text('Metodología', default=lambda self: _(
        'Revisión documental, entrevistas y verificación en campo con lista de chequeo.'))
    auditor_employee_id = fields.Many2one('hr.employee', 'Auditor interno', tracking=True)
    auditor_partner_id = fields.Many2one('res.partner', 'Auditor externo', tracking=True)
    auditor_competence = fields.Text('Idoneidad del auditor',
                                     help='Formación, licencia en SST y experiencia que lo hacen idóneo '
                                          '(art. 2.2.4.6.29, parágrafo).')
    audited_department_ids = fields.Many2many('hr.department', string='Áreas o procesos auditados')
    copasst_id = fields.Many2one('hse.committee', 'COPASST o vigía que participa en la planificación',
                                 domain=[('committee_type', 'in', ('copasst', 'vigia'))], check_company=True)
    copasst_participant_ids = fields.Many2many('hr.employee', 'hse_audit_copasst_rel', 'audit_id',
                                               'employee_id', 'Integrantes del COPASST que participaron')
    previous_audit_id = fields.Many2one('hse.audit', 'Auditoría anterior', check_company=True,
                                        help='Los resultados de auditorías previas se consideran en el programa.')
    planned_date = fields.Date('Fecha planificada', required=True, default=fields.Date.context_today)
    date_start = fields.Date('Inicio de la ejecución')
    date_end = fields.Date('Fin de la ejecución')
    line_ids = fields.One2many('hse.audit.line', 'audit_id', 'Lista de verificación', copy=True)
    finding_ids = fields.One2many('hse.audit.finding', 'audit_id', 'Hallazgos')
    action_ids = fields.One2many('safety.action', 'hse_audit_id', 'Acciones')
    conclusions = fields.Html('Conclusiones del informe')
    communicated_user_ids = fields.Many2many('res.users', string='Resultados comunicados a')
    communication_date = fields.Date('Fecha de comunicación de resultados')
    compliance_rate = fields.Float('% de aspectos conformes', compute='_compute_stats', store=True,
                                   aggregator='avg')
    pending_lines = fields.Integer('Aspectos sin evaluar', compute='_compute_stats', store=True)
    nc_count = fields.Integer('No conformidades', compute='_compute_stats', store=True)
    state = fields.Selection([
        ('planned', 'Planificada'),
        ('in_progress', 'En ejecución'),
        ('report', 'Informe'),
        ('closed', 'Cerrada'),
        ('cancelled', 'Cancelada'),
    ], string='Estado', default='planned', required=True, tracking=True, copy=False)

    @api.depends('line_ids.result', 'finding_ids.finding_type')
    def _compute_stats(self):
        for rec in self:
            evaluated = rec.line_ids.filtered(lambda l: l.result and l.result != 'na')
            ok = evaluated.filtered(lambda l: l.result in ('compliant', 'observation'))
            rec.compliance_rate = len(ok) / len(evaluated) * 100 if evaluated else 0.0
            rec.pending_lines = len(rec.line_ids.filtered(lambda l: not l.result))
            rec.nc_count = len(rec.finding_ids.filtered(lambda f: f.finding_type in ('nc_major', 'nc_minor')))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('name', '/') == '/':
                vals['name'] = self.env['ir.sequence'].next_by_code('hse.audit') or '/'
        records = super().create(vals_list)
        records._load_criteria()
        return records

    def _load_criteria(self):
        criteria = self.env['hse.audit.criterion'].search([])
        for rec in self.filtered(lambda r: not r.line_ids):
            rec.line_ids = [(0, 0, {'criterion_id': c.id, 'sequence': c.sequence}) for c in criteria]

    def _check_independence(self):
        """Art. 2.2.4.6.29: auditor interno independiente del área; nadie audita su propio trabajo."""
        for rec in self:
            if rec.audit_type == 'internal':
                auditor = rec.auditor_employee_id
                if not auditor:
                    raise UserError(_('Indique el auditor interno de %s.', rec.name))
                if auditor.department_id and auditor.department_id in rec.audited_department_ids:
                    raise UserError(_('%s pertenece a un área auditada (%s). El auditor interno debe ser '
                                      'independiente del área o proceso que verifica.',
                                      auditor.name, auditor.department_id.name))
                if auditor == rec.company_id.hse_responsible_id:
                    raise UserError(_('%s es el responsable del SG-SST: no puede auditar su propio trabajo.',
                                      auditor.name))
            elif not rec.auditor_partner_id:
                raise UserError(_('Indique el auditor externo de %s.', rec.name))

    def action_start(self):
        for rec in self:
            if rec.state != 'planned':
                raise UserError(_('Solo se inician auditorías planificadas.'))
            if not rec.copasst_id:
                raise UserError(_('La auditoría se planifica con la participación del COPASST o vigía: '
                                  'indíquelo en %s.', rec.name))
            if not rec.auditor_competence:
                raise UserError(_('Documente la idoneidad del auditor en %s.', rec.name))
        self._check_independence()
        self.write({'state': 'in_progress', 'date_start': fields.Date.context_today(self)})

    def action_to_report(self):
        for rec in self:
            if rec.pending_lines:
                raise UserError(_('Hay %s aspectos sin evaluar en %s.', rec.pending_lines, rec.name))
        self.write({'state': 'report', 'date_end': fields.Date.context_today(self)})

    def action_generate_actions(self):
        Action = self.env['safety.action']
        created = Action
        for rec in self:
            for finding in rec.finding_ids.filtered(
                    lambda f: f.finding_type in ('nc_major', 'nc_minor', 'opportunity') and not f.action_id):
                action = Action.create({
                    'name': _('%s: %s', dict(FINDING_TYPES)[finding.finding_type], finding.name),
                    'action_type': 'improvement' if finding.finding_type == 'opportunity' else 'corrective',
                    'priority': '3' if finding.finding_type == 'nc_major' else '2'
                    if finding.finding_type == 'nc_minor' else '1',
                    'assigned_to': finding.responsible_id.id,
                    'hse_audit_id': rec.id,
                    'company_id': rec.company_id.id,
                    'notes': finding.evidence,
                })
                finding.action_id = action
                created |= action
        if not created:
            raise UserError(_('No hay no conformidades ni oportunidades de mejora sin acción.'))
        return {'name': _('Acciones de la auditoría'), 'type': 'ir.actions.act_window',
                'res_model': 'safety.action', 'view_mode': 'list,form', 'domain': [('id', 'in', created.ids)]}

    def action_close(self):
        for rec in self:
            missing = []
            if rec.state != 'report':
                raise UserError(_('La auditoría %s debe estar en informe para cerrarla.', rec.name))
            if not rec.conclusions:
                missing.append(_('conclusiones del informe'))
            if not rec.communication_date or not rec.communicated_user_ids:
                missing.append(_('a quién y cuándo se comunicaron los resultados'))
            if rec.finding_ids.filtered(lambda f: f.finding_type in ('nc_major', 'nc_minor') and not f.action_id):
                missing.append(_('acciones para todas las no conformidades'))
            if missing:
                raise UserError(_('Para cerrar %s falta: %s.', rec.name, ', '.join(missing)))
        self.write({'state': 'closed'})

    def action_cancel(self):
        self.write({'state': 'cancelled'})

    def action_reset(self):
        self.write({'state': 'planned'})


class HseAuditLine(models.Model):
    _name = 'hse.audit.line'
    _description = 'Aspecto verificado en la auditoría'
    _order = 'sequence, id'

    audit_id = fields.Many2one('hse.audit', string='Auditoría', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer('Secuencia', default=10)
    criterion_id = fields.Many2one('hse.audit.criterion', 'Aspecto', required=True)
    legal_reference = fields.Char(related='criterion_id.legal_reference')
    result = fields.Selection([
        ('compliant', 'Conforme'),
        ('non_compliant', 'No conforme'),
        ('observation', 'Conforme con observación'),
        ('na', 'No aplica'),
    ], string='Resultado')
    evidence = fields.Text('Evidencia revisada')


class HseAuditFinding(models.Model):
    _name = 'hse.audit.finding'
    _description = 'Hallazgo de auditoría'
    _order = 'finding_type, id'

    audit_id = fields.Many2one('hse.audit', string='Auditoría', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='audit_id.company_id', store=True)
    finding_type = fields.Selection(FINDING_TYPES, 'Tipo', required=True, default='nc_minor')
    criterion_id = fields.Many2one('hse.audit.criterion', 'Aspecto')
    name = fields.Char('Hallazgo', required=True)
    evidence = fields.Text('Evidencia')
    requirement = fields.Char('Requisito incumplido')
    responsible_id = fields.Many2one('res.users', 'Responsable de la acción')
    action_id = fields.Many2one('safety.action', 'Acción', readonly=True)
    action_state = fields.Selection(related='action_id.state', string='Estado de la acción')


class HseReviewTopic(models.Model):
    _name = 'hse.review.topic'
    _description = 'Tema de la revisión por la alta dirección'
    _order = 'sequence, id'

    name = fields.Char('Tema', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    legal_reference = fields.Char('Referencia normativa', default='Decreto 1072/2015, art. 2.2.4.6.31')
    active = fields.Boolean('Activo', default=True)


class HseManagementReview(models.Model):
    _name = 'hse.management.review'
    _description = 'Revisión por la alta dirección'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    name = fields.Char('Nombre', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    year = fields.Integer('Año revisado', required=True,
                          default=lambda self: fields.Date.context_today(self).year)
    date = fields.Date('Fecha de la revisión', required=True, default=fields.Date.context_today)
    chaired_by = fields.Char('Preside (alta dirección)', required=True)
    participant_ids = fields.Many2many('hr.employee', string='Participantes')
    # Insumos
    audit_ids = fields.Many2many('hse.audit', string='Auditorías consideradas', check_company=True)
    assessment_id = fields.Many2one('hse.self.assessment', 'Autoevaluación de estándares', check_company=True)
    annual_plan_id = fields.Many2one('hse.annual.plan', 'Plan anual de trabajo', check_company=True)
    previous_review_id = fields.Many2one('hse.management.review', 'Revisión anterior', check_company=True)
    assessment_score = fields.Float(related='assessment_id.score', string='Puntaje de estándares (%)')
    plan_compliance = fields.Float(related='annual_plan_id.compliance_rate', string='Cumplimiento del plan (%)')
    audit_nc_count = fields.Integer('No conformidades de auditoría', compute='_compute_inputs')
    open_action_count = fields.Integer('Acciones abiertas del SG-SST', compute='_compute_inputs')
    # Desarrollo
    line_ids = fields.One2many('hse.management.review.line', 'review_id', 'Temas revisados', copy=True)
    resources_sufficient = fields.Selection([('yes', 'Suficientes'), ('partial', 'Parcialmente'),
                                             ('no', 'Insuficientes')], string='Recursos asignados')
    policy_change = fields.Boolean('Requiere cambiar la política u objetivos')
    conclusions = fields.Html('Conclusiones y decisiones')
    action_ids = fields.One2many('safety.action', 'hse_review_id', 'Acciones de mejora')
    communicated_copasst_date = fields.Date('Divulgada al COPASST o vigía')
    communicated_sst_date = fields.Date('Divulgada al responsable del SG-SST')
    state = fields.Selection([('draft', 'En preparación'), ('done', 'Realizada')], string='Estado',
                             default='draft', required=True, tracking=True)

    @api.depends('year')
    def _compute_name(self):
        for rec in self:
            rec.name = _('Revisión por la alta dirección %s', rec.year)

    def _compute_inputs(self):
        Action = self.env['safety.action']
        for rec in self:
            rec.audit_nc_count = sum(rec.audit_ids.mapped('nc_count'))
            rec.open_action_count = Action.search_count([('company_id', '=', rec.company_id.id),
                                                         ('state', 'in', ('draft', 'in_progress'))])

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        topics = self.env['hse.review.topic'].search([])
        for rec in records.filtered(lambda r: not r.line_ids):
            rec.line_ids = [(0, 0, {'topic_id': t.id, 'sequence': t.sequence}) for t in topics]
            if not rec.audit_ids:
                rec.audit_ids = self.env['hse.audit'].search([('company_id', '=', rec.company_id.id),
                                                              ('year', '=', rec.year)])
            if not rec.assessment_id:
                rec.assessment_id = self.env['hse.self.assessment'].search(
                    [('company_id', '=', rec.company_id.id), ('year', '=', rec.year)], limit=1)
            if not rec.annual_plan_id:
                rec.annual_plan_id = self.env['hse.annual.plan'].search(
                    [('company_id', '=', rec.company_id.id), ('year', '=', rec.year)], limit=1)
        return records

    def action_done(self):
        for rec in self:
            missing = []
            if not rec.conclusions:
                missing.append(_('conclusiones y decisiones'))
            if not rec.communicated_copasst_date or not rec.communicated_sst_date:
                missing.append(_('fechas de divulgación al COPASST o vigía y al responsable del SG-SST'))
            if not rec.line_ids.filtered('conclusion'):
                missing.append(_('al menos un tema revisado con su conclusión'))
            if missing:
                raise UserError(_('Para cerrar la revisión falta: %s.', ', '.join(missing)))
        self.write({'state': 'done'})

    def action_reset(self):
        self.write({'state': 'draft'})


class HseManagementReviewLine(models.Model):
    _name = 'hse.management.review.line'
    _description = 'Tema revisado por la alta dirección'
    _order = 'sequence, id'

    review_id = fields.Many2one('hse.management.review', string='Revisión', required=True,
                                ondelete='cascade', index=True)
    sequence = fields.Integer('Secuencia', default=10)
    topic_id = fields.Many2one('hse.review.topic', 'Tema', required=True)
    conclusion = fields.Text('Conclusión')
