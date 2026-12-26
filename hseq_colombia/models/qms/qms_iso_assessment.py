# -*- coding: utf-8 -*-
"""Autoevaluación (diagnóstico) del SGC frente a ISO 9001:2015, numerales 4.1 a 10.3."""
from odoo import api, fields, models, _
from odoo.exceptions import UserError

CHAPTERS = [
    ('4', '4. Contexto de la organización'), ('5', '5. Liderazgo'), ('6', '6. Planificación'),
    ('7', '7. Apoyo'), ('8', '8. Operación'), ('9', '9. Evaluación del desempeño'), ('10', '10. Mejora'),
]
LEVELS = [('compliant', 'Cumple'), ('partial', 'Cumple parcialmente'), ('non_compliant', 'No cumple'),
          ('na', 'No aplica')]
LEVEL_VALUE = {'compliant': 100.0, 'partial': 50.0, 'non_compliant': 0.0}


def maturity_label(score):
    if score >= 90:
        return 'optimized'
    if score >= 75:
        return 'managed'
    if score >= 50:
        return 'defined'
    if score >= 25:
        return 'developing'
    return 'initial'


MATURITY = [('initial', 'Inicial'), ('developing', 'En desarrollo'), ('defined', 'Definido'),
            ('managed', 'Gestionado'), ('optimized', 'Optimizado')]


STANDARDS = [('iso9001', 'ISO 9001:2015'), ('iso14001', 'ISO 14001:2015')]


class QmsIso9001Clause(models.Model):
    _name = 'qms.iso9001.clause'
    _description = 'Numeral de norma ISO (9001 / 14001)'
    _order = 'standard, sequence, id'

    standard = fields.Selection(STANDARDS, 'Norma', required=True, default='iso9001', index=True)
    code = fields.Char('Numeral', required=True)
    name = fields.Char('Requisito', required=True)
    chapter = fields.Selection(CHAPTERS, 'Capítulo', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    guidance = fields.Text('Qué verificar')
    where_in_odoo = fields.Char('Dónde se gestiona en Odoo')
    active = fields.Boolean('Activo', default=True)

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s %s' % (rec.code, rec.name)


class QmsIso9001Assessment(models.Model):
    _name = 'qms.iso9001.assessment'
    _description = 'Autoevaluación ISO (9001 / 14001)'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date desc, id desc'
    _check_company_auto = True

    standard = fields.Selection(STANDARDS, 'Norma', required=True, index=True,
                                default=lambda self: self.env.context.get('default_standard', 'iso9001'))
    name = fields.Char('Nombre', required=True, default=lambda self: self._default_name())
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    evaluator_id = fields.Many2one('res.users', 'Evaluador', default=lambda self: self.env.user)
    assessment_type = fields.Selection([('diagnostic', 'Diagnóstico inicial'), ('followup', 'Seguimiento'),
                                        ('pre_audit', 'Preauditoría de certificación')], 'Tipo',
                                       default='diagnostic', required=True)
    line_ids = fields.One2many('qms.iso9001.audit.check', 'assessment_id', 'Lista de chequeo', copy=True)
    chapter_ids = fields.One2many('qms.iso9001.chapter.result', 'assessment_id', 'Madurez por capítulo',
                                  readonly=True)
    score = fields.Float('Cumplimiento global (%)', compute='_compute_score', store=True, aggregator='avg')
    maturity = fields.Selection(MATURITY, 'Madurez', compute='_compute_score', store=True)
    pending_count = fields.Integer('Numerales sin calificar', compute='_compute_score', store=True)
    gap_count = fields.Integer('Brechas', compute='_compute_score', store=True)
    action_ids = fields.One2many('safety.action', 'iso_assessment_id', 'Plan de cierre de brechas')
    conclusions = fields.Html('Conclusiones')
    previous_id = fields.Many2one('qms.iso9001.assessment', 'Autoevaluación anterior', check_company=True)
    state = fields.Selection([('draft', 'En curso'), ('done', 'Cerrada')], 'Estado', default='draft',
                             required=True, tracking=True, copy=False)

    @api.model
    def _default_name(self, standard=None):
        standard = standard or self.env.context.get('default_standard', 'iso9001')
        label = 'ISO 14001' if standard == 'iso14001' else 'ISO 9001'
        return _('Autoevaluación %(std)s %(year)s', std=label, year=fields.Date.context_today(self).year)

    @api.depends('line_ids.compliance_level')
    def _compute_score(self):
        for rec in self:
            rated = rec.line_ids.filtered(lambda l: l.compliance_level and l.compliance_level != 'na')
            rec.score = (sum(LEVEL_VALUE[l.compliance_level] for l in rated) / len(rated)) if rated else 0.0
            rec.maturity = maturity_label(rec.score) if rated else False
            rec.pending_count = len(rec.line_ids.filtered(lambda l: not l.compliance_level))
            rec.gap_count = len(rec.line_ids.filtered(lambda l: l.compliance_level in ('partial', 'non_compliant')))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('standard') and not vals.get('name'):
                vals['name'] = self._default_name(vals['standard'])
        records = super().create(vals_list)
        Clause = self.env['qms.iso9001.clause']
        for rec in records.filtered(lambda r: not r.line_ids):
            clauses = Clause.search([('standard', '=', rec.standard)])
            rec.line_ids = [(0, 0, {'clause_id': c.id, 'sequence': c.sequence}) for c in clauses]
        records._refresh_chapters()
        return records

    def write(self, vals):
        res = super().write(vals)
        if 'line_ids' in vals:
            self._refresh_chapters()
        return res

    def _refresh_chapters(self):
        for rec in self:
            values = []
            for code, _label in CHAPTERS:
                lines = rec.line_ids.filtered(lambda l: l.chapter == code)
                rated = lines.filtered(lambda l: l.compliance_level and l.compliance_level != 'na')
                score = (sum(LEVEL_VALUE[l.compliance_level] for l in rated) / len(rated)) if rated else 0.0
                values.append({'chapter': code, 'clause_count': len(lines), 'rated_count': len(rated),
                               'score': score, 'maturity': maturity_label(score) if rated else False,
                               'gap_count': len(lines.filtered(
                                   lambda l: l.compliance_level in ('partial', 'non_compliant')))})
            rec.chapter_ids = [(5, 0, 0)] + [(0, 0, v) for v in values]

    def action_refresh(self):
        self._refresh_chapters()
        return True

    def action_generate_gap_plan(self):
        Action = self.env['safety.action']
        created = Action
        for rec in self:
            for line in rec.line_ids.filtered(
                    lambda l: l.compliance_level in ('partial', 'non_compliant') and not l.gap_action_id):
                line.gap_action_id = Action.create({
                    'name': _('Cerrar brecha %(code)s %(name)s', code=line.clause_id.code, name=line.clause_id.name),
                    'action_type': 'improvement',
                    'management_system': 'environment' if rec.standard == 'iso14001' else 'quality',
                    'priority': '2' if line.compliance_level == 'non_compliant' else '1',
                    'assigned_to': line.responsible_id.id or rec.evaluator_id.id,
                    'due_date': line.target_date,
                    'iso_assessment_id': rec.id, 'company_id': rec.company_id.id,
                    'notes': line.gap_description or line.evidence,
                })
                created |= line.gap_action_id
        if not created:
            raise UserError(_('No hay numerales con brecha sin acción.'))
        return {'name': _('Plan de cierre de brechas'), 'type': 'ir.actions.act_window',
                'res_model': 'safety.action', 'view_mode': 'list,form', 'domain': [('id', 'in', created.ids)]}

    def action_done(self):
        for rec in self:
            if rec.pending_count:
                raise UserError(_('Hay %s numerales sin calificar.', rec.pending_count))
        self._refresh_chapters()
        self.write({'state': 'done'})

    def action_reset(self):
        self.write({'state': 'draft'})


class QmsIso9001AuditCheck(models.Model):
    _name = 'qms.iso9001.audit.check'
    _description = 'Numeral evaluado en la autoevaluación ISO 9001'
    _order = 'sequence, id'

    assessment_id = fields.Many2one('qms.iso9001.assessment', 'Autoevaluación', required=True, ondelete='cascade',
                                    index=True)
    company_id = fields.Many2one(related='assessment_id.company_id', store=True)
    sequence = fields.Integer('Secuencia', default=10)
    clause_id = fields.Many2one('qms.iso9001.clause', 'Numeral', required=True)
    clause = fields.Char(related='clause_id.code', string='Código', store=True)
    chapter = fields.Selection(related='clause_id.chapter', store=True)
    guidance = fields.Text(related='clause_id.guidance')
    where_in_odoo = fields.Char(related='clause_id.where_in_odoo')
    compliance_level = fields.Selection(LEVELS, 'Calificación')
    evidence = fields.Text('Evidencia')
    gap_description = fields.Text('Brecha')
    responsible_id = fields.Many2one('res.users', 'Responsable del cierre')
    target_date = fields.Date('Fecha objetivo')
    gap_action_id = fields.Many2one('safety.action', 'Acción de cierre', readonly=True, copy=False)
    gap_action_state = fields.Selection(related='gap_action_id.state', string='Estado de la acción')

    def write(self, vals):
        res = super().write(vals)
        if 'compliance_level' in vals:
            self.assessment_id._refresh_chapters()
        return res


class QmsIso9001ChapterResult(models.Model):
    _name = 'qms.iso9001.chapter.result'
    _description = 'Madurez por capítulo de ISO 9001'
    _order = 'chapter_sequence'

    assessment_id = fields.Many2one('qms.iso9001.assessment', required=True, ondelete='cascade', index=True)
    chapter = fields.Selection(CHAPTERS, 'Capítulo', required=True)
    chapter_sequence = fields.Integer(compute='_compute_seq', store=True)
    clause_count = fields.Integer('Numerales')
    rated_count = fields.Integer('Calificados')
    gap_count = fields.Integer('Brechas')
    score = fields.Float('Cumplimiento (%)')
    maturity = fields.Selection(MATURITY, 'Madurez')

    @api.depends('chapter')
    def _compute_seq(self):
        for rec in self:
            rec.chapter_sequence = int(rec.chapter or 0)
