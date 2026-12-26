# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

SEVERITY = [
    ('info', 'Información'),
    ('warning', 'Advertencia'),
    ('error', 'Error'),
]

PYTHON_CODE_HELP = """# Variables disponibles:
#  line: línea de la revisión (hr.provision.review.line)
#  review: revisión, rule: esta regla, tolerance: tolerancia en pesos de la revisión
#  abs, round, min, max
# Asigne a `result` un diccionario cuando la línea incumple la regla:
#  result = {'message': '...', 'expected': 0.0, 'actual': 0.0}
# o deje `result` vacío si la línea está bien.
result = False
"""


class HrProvisionRule(models.Model):
    _name = 'hr.provision.rule'
    _description = 'Regla de validación de provisiones'
    _inherit = ['mail.thread']
    _order = 'code, company_id'

    code = fields.Char(string='Código', required=True, tracking=True)
    name = fields.Char(string='Regla', required=True, translate=True, tracking=True)
    description = fields.Text(string='Descripción')
    concept_ids = fields.Many2many(
        'hr.provision.concept', string='Conceptos',
        help='Conceptos a los que aplica. Vacío: todos.')
    severity = fields.Selection(SEVERITY, string='Severidad', required=True, default='warning', tracking=True)
    active = fields.Boolean(string='Activa', default=True, tracking=True)
    threshold = fields.Float(
        string='Umbral', tracking=True,
        help='Parámetro propio de la regla (porcentaje de variación, días, etc.). Cero: '
             'usa las tolerancias de la revisión.')
    legal_ref = fields.Char(string='Norma')
    suggested_action = fields.Text(string='Acción sugerida')
    company_id = fields.Many2one(
        'res.company', string='Compañía',
        help='Vacío: aplica a todas las compañías. Una regla de una compañía con el mismo '
             'código reemplaza a la general para esa compañía.')
    builtin = fields.Boolean(
        string='Regla del sistema', readonly=True,
        help='Su lógica está en el módulo; se puede activar, desactivar o ajustar el umbral.')
    python_code = fields.Text(
        string='Código Python', groups='base.group_system', default=PYTHON_CODE_HELP,
        help='Solo para reglas propias. Lo edita un administrador.')
    lesson_id = fields.Many2one('hr.provision.ai.lesson', string='Lección de origen', readonly=True)
    issue_count = fields.Integer(string='Inconsistencias', compute='_compute_issue_count')

    _code_company_uniq = models.Constraint(
        'UNIQUE (code, company_id)', 'Ya existe una regla con este código para la compañía.')

    def _compute_issue_count(self):
        data = self.env['hr.provision.review.issue']._read_group(
            [('rule_id', 'in', self.ids)], ['rule_id'], ['__count'])
        counts = {rule.id: count for rule, count in data}
        for rule in self:
            rule.issue_count = counts.get(rule.id, 0)

    @api.constrains('builtin', 'python_code')
    def _check_python_code(self):
        for rule in self.sudo():
            if not rule.builtin and not (rule.python_code or '').strip():
                raise ValidationError(_("La regla %s no es del sistema: escriba su código Python.", rule.code))

    def write(self, vals):
        if 'python_code' in vals and not self.env.is_system():
            raise AccessError(_("Solo un administrador puede cambiar el código de una regla."))
        return super().write(vals)

    @api.model
    def _get_rules_for_company(self, company):
        """Active rules for the company: the company rule replaces the general one with the same code."""
        rules = self.with_context(active_test=False).search([('company_id', 'in', (company.id, False))])
        by_code = {}
        for rule in rules.sorted(lambda r: bool(r.company_id)):
            by_code[rule.code] = rule
        return self.browse([rule.id for rule in by_code.values() if rule.active])

    def action_open_issues(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Inconsistencias de %s', self.code),
            'res_model': 'hr.provision.review.issue',
            'view_mode': 'list,form',
            'domain': [('rule_id', '=', self.id)],
        }
