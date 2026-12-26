# -*- coding: utf-8 -*-
"""Consultas al asistente de IA sobre una planilla, un hallazgo o la norma.

Cada consulta guarda la pregunta, la respuesta, las normas citadas y la calificación del
usuario. Una respuesta calificada como "no útil" con la corrección queda como aprendizaje."""
from markupsafe import Markup, escape

from odoo import api, fields, models, _
from odoo.exceptions import UserError


def _to_html(text):
    """Convierte el texto de la IA (párrafos, viñetas con '-' o '*') a HTML simple y seguro."""
    html, items = [], []

    def flush():
        if items:
            html.append(Markup('<ul>%s</ul>') % Markup('').join(Markup('<li>%s</li>') % i for i in items))
            items.clear()
    for raw in (text or '').splitlines():
        line = raw.strip()
        if line[:2] in ('- ', '* ', '• '):
            items.append(escape(line[2:]))
            continue
        flush()
        if line:
            html.append(Markup('<p>%s</p>') % escape(line))
    flush()
    return Markup('').join(html)


class HrPilaAiQuery(models.Model):
    _name = 'hr.pila.ai.query'
    _description = 'Consulta al asistente de IA de PILA'
    _order = 'id desc'
    _rec_name = 'name'

    name = fields.Char('Consulta', compute='_compute_name', store=True)
    question = fields.Text('Pregunta', required=True)
    contribution_id = fields.Many2one('hr.contribution.form', 'Planilla', ondelete='cascade', index=True)
    finding_id = fields.Many2one('hr.pila.review.finding', 'Hallazgo', ondelete='set null')
    contract_id = fields.Many2one('hr.contract', 'Contrato')
    employee_id = fields.Many2one('hr.employee', 'Empleado', related='contract_id.employee_id', store=True)
    period_id = fields.Many2one(related='contribution_id.period_id', store=True)
    parent_id = fields.Many2one('hr.pila.ai.query', 'Consulta anterior', ondelete='set null')
    child_ids = fields.One2many('hr.pila.ai.query', 'parent_id', 'Repreguntas')
    state = fields.Selection([('draft', 'Sin responder'), ('answered', 'Respondida'), ('error', 'Error')],
                             'Estado', default='draft', required=True)
    answer = fields.Text('Respuesta (texto)', readonly=True)
    answer_html = fields.Html('Respuesta', readonly=True, sanitize=True)
    actions_html = fields.Html('Acciones sugeridas', readonly=True, sanitize=True)
    norm_ids = fields.Many2many('hr.pila.norm', string='Normas citadas', readonly=True)
    norm_validated = fields.Boolean('Sustento verificado', readonly=True, default=True)
    confidence = fields.Float('Confianza', readonly=True)
    provider = fields.Char('Proveedor', readonly=True)
    ai_model = fields.Char('Modelo', readonly=True)
    request_payload = fields.Text('Solicitud enviada', readonly=True, groups='hr_payroll_co.manager_payslip')
    feedback = fields.Selection([('useful', 'Útil'), ('not_useful', 'No útil')], 'Calificación', readonly=True)
    feedback_note = fields.Text('Corrección o comentario',
                                help='Si la respuesta no fue útil, explique el criterio correcto: queda como aprendizaje del asistente.')
    lesson_id = fields.Many2one('hr.pila.review.lesson', 'Aprendizaje generado', readonly=True)
    user_id = fields.Many2one('res.users', 'Consultado por', default=lambda self: self.env.user, readonly=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)

    @api.depends('question')
    def _compute_name(self):
        for rec in self:
            q = ' '.join((rec.question or '').split())
            rec.name = q[:80] + ('…' if len(q) > 80 else '')

    @api.onchange('finding_id')
    def _onchange_finding_id(self):
        if self.finding_id:
            self.contribution_id = self.finding_id.contribution_id
            self.contract_id = self.finding_id.contract_id

    # ------------------------------------------------------------------ #
    def _reopen(self):
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id,
                'view_mode': 'form', 'target': self.env.context.get('pila_query_target', 'new'),
                'name': _('Consulta al asistente')}

    def action_ask(self):
        self.ensure_one()
        if not (self.question or '').strip():
            raise UserError(_('Escriba la pregunta.'))
        result = self.env['hr.pila.ai'].answer_query(self)
        self.write(result)
        return self._reopen()

    def action_followup(self):
        self.ensure_one()
        new = self.create({
            'question': _('(Repregunta) '), 'parent_id': self.id, 'contribution_id': self.contribution_id.id,
            'finding_id': self.finding_id.id, 'contract_id': self.contract_id.id, 'company_id': self.company_id.id,
        })
        return new._reopen()

    def action_feedback_useful(self):
        self.write({'feedback': 'useful'})
        return self._reopen()

    def action_feedback_not_useful(self):
        self.ensure_one()
        if not (self.feedback_note or '').strip():
            raise UserError(_('Escriba en "Corrección o comentario" cuál es el criterio correcto: '
                              'así el asistente aprende y no repite el error.'))
        Lesson = self.env['hr.pila.review.lesson']
        key = {'kind': 'criterion', 'scope': 'contract' if self.contract_id else 'company',
               'rule_code': self.finding_id.rule_code or False, 'field_name': False,
               'contract_id': self.contract_id.id, 'company_id': self.company_id.id}
        lesson = Lesson._register_lesson(key, {
            'name': _('Corrección a la IA: %s') % (self.name or ''), 'note': self.feedback_note,
            'example': _('Pregunta: %(q)s\nRespuesta de la IA: %(a)s', q=self.question, a=(self.answer or '')[:2000]),
            'contribution_id': self.contribution_id.id, 'rule_id': self.finding_id.rule_id.id,
        })
        lesson.sudo().query_id = self.id
        self.write({'feedback': 'not_useful', 'lesson_id': lesson.id})
        return self._reopen()

    def action_open_lesson(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'hr.pila.review.lesson', 'res_id': self.lesson_id.id,
                'view_mode': 'form', 'target': 'current'}
