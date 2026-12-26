# -*- coding: utf-8 -*-
"""Aprendizajes del asistente: lo que el equipo de nómina decide al resolver hallazgos,
al corregir líneas a mano o al calificar las respuestas de la IA queda como criterio de la
empresa. Las revisiones siguientes y las consultas a la IA los usan."""
from odoo import api, fields, models, _
from odoo.exceptions import UserError

LESSON_KIND = [
    ('exception', 'Excepción (no es error)'),
    ('correction', 'Corrección confirmada'),
    ('adjustment', 'Ajuste manual en la planilla'),
    ('criterion', 'Criterio de la empresa'),
]
LESSON_SCOPE = [('contract', 'Solo este contrato'), ('company', 'Toda la compañía')]
LESSON_STATE = [('proposed', 'Por aprobar'), ('approved', 'Aprobado'), ('rejected', 'Rechazado')]


class HrPilaReviewLesson(models.Model):
    _name = 'hr.pila.review.lesson'
    _description = 'Aprendizaje de la revisión de PILA'
    _order = 'state, last_date desc, id desc'

    name = fields.Char('Aprendizaje', required=True)
    kind = fields.Selection(LESSON_KIND, 'Tipo', required=True, default='criterion')
    scope = fields.Selection(LESSON_SCOPE, 'Alcance', required=True, default='contract')
    state = fields.Selection(LESSON_STATE, 'Estado', required=True, default='proposed')
    rule_id = fields.Many2one('hr.pila.review.rule', 'Regla')
    rule_code = fields.Char('Código de regla', index=True)
    contract_id = fields.Many2one('hr.contract', 'Contrato', index=True)
    employee_id = fields.Many2one('hr.employee', 'Empleado', related='contract_id.employee_id', store=True)
    field_name = fields.Char('Campo')
    note = fields.Text('Criterio', required=True,
                       help='Lo que se aprendió, en palabras del equipo de nómina. Es el texto que recibe la IA.')
    example = fields.Text('Caso de origen', readonly=True)
    value_before = fields.Char('Valor anterior', readonly=True)
    value_after = fields.Char('Valor aplicado', readonly=True)
    auto_dismiss = fields.Boolean(
        'Descartar automáticamente',
        help='Solo excepciones aprobadas: en las próximas revisiones el hallazgo de esta regla para este contrato '
             'se crea descartado, con este aprendizaje como justificación. Si no se marca, el hallazgo sale '
             'abierto con el antecedente para que el analista decida.')
    date_to = fields.Date('Válido hasta', help='Vacío = sin vencimiento.')
    times = fields.Integer('Veces', default=1, readonly=True, help='Veces que se repitió la misma decisión.')
    last_date = fields.Datetime('Última vez', default=fields.Datetime.now, readonly=True)
    contribution_id = fields.Many2one('hr.contribution.form', 'Planilla de origen', ondelete='set null', readonly=True)
    period_id = fields.Many2one(related='contribution_id.period_id', store=True, string='Periodo de origen')
    finding_ids = fields.Many2many('hr.pila.review.finding', 'hr_pila_lesson_finding_rel', 'lesson_id', 'finding_id',
                                  'Hallazgos de origen', readonly=True)
    query_id = fields.Many2one('hr.pila.ai.query', 'Consulta de origen', ondelete='set null', readonly=True)
    user_id = fields.Many2one('res.users', 'Registrado por', default=lambda self: self.env.user, readonly=True)
    approved_by_id = fields.Many2one('res.users', 'Aprobado por', readonly=True)
    approved_date = fields.Datetime('Fecha de aprobación', readonly=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    active = fields.Boolean(default=True)

    # ------------------------------------------------------------------ #
    def _is_manager(self):
        return self.env.user.has_group('hr_payroll_co.manager_payslip')

    def action_approve(self):
        if not self._is_manager():
            raise UserError(_('Solo el jefe de nómina aprueba aprendizajes.'))
        self.write({'state': 'approved', 'approved_by_id': self.env.user.id, 'approved_date': fields.Datetime.now()})

    def action_reject(self):
        if not self._is_manager():
            raise UserError(_('Solo el jefe de nómina rechaza aprendizajes.'))
        self.write({'state': 'rejected', 'auto_dismiss': False})

    def action_reset(self):
        self.write({'state': 'proposed', 'approved_by_id': False, 'approved_date': False})

    # ------------------------------------------------------------------ #
    # Registro automático
    # ------------------------------------------------------------------ #
    @api.model
    def _auto_approve(self):
        icp = self.env['ir.config_parameter'].sudo()
        auto = icp.get_param('hr_pila_review.lesson_auto_approve', 'True') not in ('False', '0', '')
        return auto and self._is_manager()

    @api.model
    def _learn_adjustments_enabled(self):
        icp = self.env['ir.config_parameter'].sudo()
        return icp.get_param('hr_pila_review.learn_manual_adjustments', 'True') not in ('False', '0', '')

    @staticmethod
    def _fmt(value):
        if isinstance(value, bool) or value is None:
            return {True: 'Sí', False: 'No', None: '-'}[value]
        if isinstance(value, float):
            if value and abs(value) < 1:
                return ('%.5f' % value).rstrip('0')
            return '{:,.0f}'.format(value).replace(',', '.')
        if isinstance(value, models.BaseModel):
            return value.display_name or '-'
        return str(value).strip() or '-'

    @api.model
    def _register_lesson(self, key, vals, finding=None):
        """Crea el aprendizaje o suma una repetición al existente con la misma clave."""
        Lesson = self.sudo()
        domain = [('kind', '=', key['kind']), ('rule_code', '=', key.get('rule_code') or False),
                  ('field_name', '=', key.get('field_name') or False), ('state', '!=', 'rejected'),
                  ('company_id', '=', key['company_id']), ('scope', '=', key['scope'])]
        if key['scope'] == 'contract':
            domain.append(('contract_id', '=', key.get('contract_id') or False))
        lesson = Lesson.search(domain, limit=1)
        # Los ajustes manuales no traen explicación: siempre quedan por aprobar para que alguien escriba el porqué
        approve = self._auto_approve() and key['kind'] != 'adjustment'
        if lesson:
            upd = {'times': lesson.times + 1, 'last_date': fields.Datetime.now(), 'note': vals.get('note') or lesson.note}
            for k in ('value_before', 'value_after', 'example', 'contribution_id'):
                if vals.get(k):
                    upd[k] = vals[k]
            if finding:
                upd['finding_ids'] = [(4, finding.id)]
            if approve and lesson.state != 'approved':
                upd.update(state='approved', approved_by_id=self.env.user.id, approved_date=fields.Datetime.now())
            lesson.write(upd)
            return lesson
        vals = dict(vals, kind=key['kind'], scope=key['scope'], rule_code=key.get('rule_code') or False,
                    field_name=key.get('field_name') or False, company_id=key['company_id'],
                    contract_id=key.get('contract_id') or False, user_id=self.env.user.id)
        if finding:
            vals['finding_ids'] = [(4, finding.id)]
        if approve:
            vals.update(state='approved', approved_by_id=self.env.user.id, approved_date=fields.Datetime.now())
        return Lesson.create(vals)

    @api.model
    def learn_from_finding(self, finding):
        """Se llama al resolver un hallazgo: descartado = excepción, aplicado/corregido = corrección."""
        if finding.lesson_scope == 'none':
            return False
        kind = 'exception' if finding.state == 'dismissed' else 'correction'
        if kind == 'exception':
            note = finding.resolution_note or ''
            name = _('%(code)s descartado: %(title)s', code=finding.rule_code or 'IA', title=finding.title)
        else:
            note = finding.resolution_note or _('Se corrigió %(field)s: %(before)s → %(after)s',
                                                field=finding.apply_field or finding.field_name or '-',
                                                before=finding.current_value or '-',
                                                after=finding.expected_value or '-')
            name = _('%(code)s corregido: %(title)s', code=finding.rule_code or 'IA', title=finding.title)
        key = {
            'kind': kind, 'scope': finding.lesson_scope, 'rule_code': finding.rule_code,
            'field_name': finding.field_name if finding.source == 'rule' else (finding.field_name or finding.title[:60]),
            'contract_id': finding.contract_id.id, 'company_id': finding.contribution_id.company_id.id,
        }
        return self._register_lesson(key, {
            'name': name[:250], 'note': note, 'rule_id': finding.rule_id.id,
            'example': finding.message, 'value_before': finding.current_value, 'value_after': finding.expected_value,
            'contribution_id': finding.contribution_id.id,
        }, finding=finding)

    @api.model
    def learn_from_adjustment(self, line, field_name, before, after):
        """Ajuste manual de una línea de planilla calculada."""
        field = line._fields[field_name]
        label = field.string or field_name
        emp = line.contract_id.employee_id.name or line.contract_id.name
        # El criterio va a la IA: sin nombre del empleado (el contrato va aparte y se anonimiza)
        before, after = self._fmt(before), self._fmt(after)
        note = _('Se ajustó a mano "%(label)s" de %(before)s a %(after)s en la línea %(kind)s.',
                 label=label, before=before, after=after,
                 kind=_('principal') if line.main else (line.leave_id.leave_type_id.name or _('de novedad')))
        key = {'kind': 'adjustment', 'scope': 'contract', 'rule_code': False, 'field_name': field_name,
               'contract_id': line.contract_id.id, 'company_id': line.contribution_id.company_id.id}
        return self._register_lesson(key, {
            'name': _('Ajuste manual: %(label)s (%(emp)s)', label=label, emp=emp)[:250], 'note': note,
            'value_before': before, 'value_after': after, 'contribution_id': line.contribution_id.id,
        })

    # ------------------------------------------------------------------ #
    # Uso en las revisiones y en la IA
    # ------------------------------------------------------------------ #
    @api.model
    def _valid_domain(self, company, date_ref=None):
        date_ref = date_ref or fields.Date.context_today(self)
        return [('state', '=', 'approved'), ('company_id', '=', company.id),
                '|', ('date_to', '=', False), ('date_to', '>=', date_ref)]

    @api.model
    def get_exceptions(self, company, date_ref=None):
        """{(rule_code, contract_id|False, field_name|False): lesson} de las excepciones aprobadas."""
        res = {}
        for lesson in self.sudo().search(self._valid_domain(company, date_ref) + [('kind', '=', 'exception')]):
            cid = lesson.contract_id.id if lesson.scope == 'contract' else False
            res[(lesson.rule_code, cid, lesson.field_name or False)] = lesson
        return res

    @api.model
    def match_exception(self, exceptions, rule_code, contract_id, field_name):
        for key in ((rule_code, contract_id or False, field_name or False), (rule_code, contract_id or False, False),
                    (rule_code, False, field_name or False), (rule_code, False, False)):
            if key in exceptions:
                return exceptions[key]
        return False

    @api.model
    def ai_context(self, company, contract_ids=None, alias=None, limit=80):
        """Aprendizajes aprobados para el prompt. ``alias`` traduce contrato → identificador anónimo."""
        domain = self._valid_domain(company)
        if contract_ids is not None:
            domain += ['|', ('scope', '=', 'company'), ('contract_id', 'in', list(contract_ids))]
        kinds = dict(LESSON_KIND)
        res = []
        for lesson in self.sudo().search(domain, order='times desc, last_date desc', limit=limit):
            cid = lesson.contract_id.id
            res.append({
                'id': lesson.id, 'tipo': kinds.get(lesson.kind), 'alcance': lesson.scope,
                'regla': lesson.rule_code or None, 'campo': lesson.field_name or None,
                'contrato_id': (alias(cid) if alias else cid) if cid else None,
                'criterio': lesson.note, 'veces': lesson.times,
                'valor_anterior': lesson.value_before or None, 'valor_aplicado': lesson.value_after or None,
            })
        return res
