# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError

LESSON_KINDS = [
    ('missed', 'Error omitido'),
    ('false_positive', 'Falso positivo'),
    ('wrong_explanation', 'Explicación incorrecta'),
]
LESSON_STATES = [
    ('draft', 'Propuesta'),
    ('approved', 'Aprobada'),
    ('rejected', 'Rechazada'),
    ('inactive', 'Inactiva'),
    ('rule', 'Convertida en regla'),
]
LESSON_SCOPES = [
    ('company', 'Empresa'),
    ('catalog', 'Catálogo Od.One (todas las empresas)'),
]
EVENT_TYPES = [
    ('salary_change', 'Cambio de salario'),
    ('unpaid_leave', 'Licencia no remunerada'),
    ('maternity', 'Licencia de maternidad o paternidad'),
    ('sickness', 'Incapacidad'),
    ('vacation', 'Vacaciones'),
    ('retirement', 'Retiro'),
    ('integral', 'Salario integral'),
    ('apprentice', 'Aprendiz'),
    ('variable', 'Salario variable'),
]
RULE_TEMPLATE = """# Regla creada desde la lección {name}
# Condición propuesta por la IA (revísela antes de activar la regla):
# {condition}
result = False
"""


class HrProvisionAiLesson(models.Model):
    _name = 'hr.provision.ai.lesson'
    _description = 'Lección aprendida del asistente de provisiones'
    _inherit = ['mail.thread']
    _order = 'state, id desc'

    name = fields.Char(string='Lección', required=True, tracking=True)
    description = fields.Text(string='Descripción', tracking=True,
                              help='Qué revisar, en qué condiciones y con qué valor esperado, en forma general.')
    user_report = fields.Text(string='Reporte del usuario', readonly=True,
                              help='Lo que escribió el usuario al reportar. No se envía a la IA en las revisiones.')
    kind = fields.Selection(LESSON_KINDS, string='Tipo', required=True, default='missed', tracking=True)
    scope = fields.Selection(LESSON_SCOPES, string='Alcance', required=True, default='company', tracking=True)
    company_id = fields.Many2one('res.company', string='Compañía', default=lambda self: self.env.company)
    concept_ids = fields.Many2many('hr.provision.concept', string='Conceptos')
    contract_type_ids = fields.Many2many('hr.contract.type', string='Tipos de contrato')
    event_types = fields.Char(string='Novedades', help='Novedades a las que aplica, separadas por coma: ' +
                              ', '.join(code for code, __ in EVENT_TYPES))
    expected_behavior = fields.Text(string='Comportamiento esperado', tracking=True)
    legal_ref = fields.Char(string='Norma', tracking=True)
    proposed_condition = fields.Text(string='Condición propuesta para regla',
                                     help='Condición y umbral que propone la IA si la lección se vuelve regla.')
    proposed_threshold = fields.Float(string='Umbral propuesto')
    example_line_id = fields.Many2one('hr.provision.review.line', string='Caso de origen', ondelete='set null')
    example_issue_id = fields.Many2one('hr.provision.review.issue', string='Hallazgo de origen', ondelete='set null')
    state = fields.Selection(LESSON_STATES, string='Estado', default='draft', required=True, tracking=True)
    catalog_requested = fields.Boolean(string='Propuesta al catálogo Od.One', tracking=True)
    times_applied = fields.Integer(string='Veces enviada', readonly=True)
    hits = fields.Integer(string='Aciertos', readonly=True)
    false_positives = fields.Integer(string='Falsos positivos', readonly=True)
    needs_review = fields.Boolean(string='Requiere revisión', compute='_compute_needs_review', store=True)
    created_by = fields.Many2one('res.users', string='Reportada por', default=lambda self: self.env.user, readonly=True)
    approved_by = fields.Many2one('res.users', string='Aprobada por', readonly=True, tracking=True)
    approved_date = fields.Datetime(string='Aprobada el', readonly=True)
    rule_id = fields.Many2one('hr.provision.rule', string='Regla generada', readonly=True)
    drafting = fields.Boolean(string='La IA está redactando', readonly=True)

    @api.depends('hits', 'false_positives')
    def _compute_needs_review(self):
        for lesson in self:
            lesson.needs_review = lesson.false_positives >= 3 and lesson.false_positives > lesson.hits

    def _event_codes(self):
        return [code.strip() for code in (self.event_types or '').split(',') if code.strip()]

    def action_approve(self):
        for lesson in self:
            if lesson.state not in ('draft', 'inactive'):
                raise UserError(_("Solo se aprueba una lección propuesta o inactiva."))
            if not (lesson.description or lesson.expected_behavior):
                raise UserError(_("Describa la lección antes de aprobarla."))
            lesson._check_contradiction()
        self.write({'state': 'approved', 'approved_by': self.env.uid, 'approved_date': fields.Datetime.now()})

    def _check_contradiction(self):
        """A false positive on a deterministic rule is fixed in the rule, not with a lesson."""
        self.ensure_one()
        issue = self.example_issue_id
        if self.kind == 'false_positive' and issue and issue.origin == 'rule' and issue.rule_id.active:
            raise UserError(_(
                "La lección contradice la regla vigente %s, que es determinista: ajuste su umbral o "
                "desactívela en lugar de aprobar la lección.", issue.rule_code))

    def action_reject(self):
        self.write({'state': 'rejected'})

    def action_deactivate(self):
        self.write({'state': 'inactive'})

    def action_request_catalog(self):
        self.write({'catalog_requested': True})
        for lesson in self:
            lesson.message_post(body=_("Lección propuesta al catálogo de la localización Od.One."))

    def action_convert_to_rule(self):
        self.ensure_one()
        if self.state != 'approved':
            raise UserError(_("Solo una lección aprobada se convierte en regla."))
        number = self.env['hr.provision.rule'].with_context(active_test=False).search_count(
            [('code', '=like', 'LEC-%')]) + 1
        rule = self.env['hr.provision.rule'].sudo().create({
            'code': f'LEC-{number:03d}',
            'name': self.name,
            'description': self.description,
            'concept_ids': [(6, 0, self.concept_ids.ids)],
            'severity': 'warning',
            'active': False,
            'threshold': self.proposed_threshold,
            'legal_ref': self.legal_ref,
            'suggested_action': self.expected_behavior,
            'company_id': self.company_id.id if self.scope == 'company' else False,
            'python_code': RULE_TEMPLATE.format(name=self.name, condition=(self.proposed_condition or '-').replace(
                '\n', '\n# ')),
            'lesson_id': self.id,
        })
        self.write({'state': 'rule', 'rule_id': rule.id})
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.provision.rule',
            'res_id': rule.id,
            'view_mode': 'form',
        }

    @api.model
    def _select_for_lines(self, company, lines, limit):
        """Approved lessons relevant to the lines, most effective first, up to the limit."""
        lessons = self.search([
            ('state', '=', 'approved'),
            '|', ('scope', '=', 'catalog'), ('company_id', '=', company.id),
        ])
        concepts = lines.concept_id
        contract_types = lines.contract_type_id
        events = set()
        if any(lines.mapped('salary_changed')):
            events.add('salary_change')
        if any(lines.mapped('unpaid_leave_days_period')):
            events.add('unpaid_leave')
        if any(lines.mapped('retired')):
            events.add('retirement')
        if 'integral' in lines.mapped('wage_type'):
            events.add('integral')
        if 'aprendiz' in lines.mapped('wage_type'):
            events.add('apprentice')
        if any(lines.mapped('variable_avg')):
            events.add('variable')

        def relevant(lesson):
            if lesson.concept_ids and not (lesson.concept_ids & concepts):
                return False
            if lesson.contract_type_ids and not (lesson.contract_type_ids & contract_types):
                return False
            codes = lesson._event_codes()
            return not codes or bool(events & set(codes))

        selected = lessons.filtered(relevant).sorted(lambda l: (l.hits - l.false_positives, l.id), reverse=True)
        return selected[:limit]
