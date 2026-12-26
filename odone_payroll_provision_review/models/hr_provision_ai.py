# -*- coding: utf-8 -*-
"""
AI assistant of the provision review.

Every call to the LLM is a request (hr.provision.ai.request) processed by a cron, so
no worker waits for the provider and the payroll never calls the AI. The model only
reads the review through read-only tools; the numbers always come from Odoo.
"""
import json
import logging
import re
import time
from datetime import timedelta

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..utils.ai_usage import collect_usage

try:
    from markdown2 import markdown as _markdown
except ImportError:
    _markdown = None

_logger = logging.getLogger(__name__)

REQUEST_KINDS = [
    ('analyze', 'Analizar acumulado'),
    ('explain', 'Explicar diferencia'),
    ('chat', 'Pregunta'),
    ('lesson_draft', 'Redactar lección'),
]
REQUEST_STATES = [
    ('queued', 'En cola'),
    ('running', 'Procesando'),
    ('done', 'Terminada'),
    ('error', 'Error'),
    ('blocked', 'Bloqueada por presupuesto'),
]
MESSAGE_ROLES = [
    ('user', 'Usuario'),
    ('assistant', 'IA'),
    ('error', 'Error'),
]
PSEUDONYM_RE = re.compile(r'\bEMP-(\d{5,})\b')
CRON_TIME_BUDGET = 540
BUDGET_ALERT_RATIO = 0.8

ANALYZE_PROMPT = """Analiza el acumulado de provisiones de la revisión.
1. Llama primero get_review_summary y get_rules.
2. Profundiza con find_lines, get_line_trace, get_movements, get_employee_events y get_accounting_balance en las líneas con mayor diferencia o con inconsistencias.
3. Aplica cada lección aprendida que recibiste: di si la aplicaste y con qué resultado.
Responde SOLO con un objeto JSON, sin texto adicional, con esta forma:
{"summary": "resumen ejecutivo en markdown, máximo 15 líneas",
 "findings": [{"line_id": 0, "severity": "error|warning|info", "title": "...", "probable_cause": "...",
               "impact": 0.0, "action": "...", "legal_ref": "...", "lesson_id": null}],
 "lessons_applied": [{"lesson_id": 0, "applied": true, "result": "..."}]}
Prioriza los hallazgos de mayor impacto. No repitas las inconsistencias que ya marcaron las reglas salvo que aportes la causa. Cada cifra que cites debe venir de una herramienta."""

EXPLAIN_PROMPT = """Explica por qué el saldo provisionado de la línea {line_id} difiere de la obligación recalculada y del saldo contable.
Usa get_line_trace, get_movements, get_employee_events y get_accounting_balance de esa línea. Responde paso a paso: base, días, fórmula, nóminas y norma; termina con la causa más probable y la acción sugerida (el ajuste lo hace la nómina y lo aprueba un usuario)."""

CHAT_PROMPT_SUFFIX = """

(Contesta paso a paso citando base, días, fórmula, nóminas y norma, y cita el id de la línea de la que sale cada cifra como [línea N].)"""

LESSON_PROMPT = """Un usuario reportó lo siguiente sobre la revisión de provisiones ({kind}):
---
{report}
---
{context}
Redacta una lección aprendida en forma GENERAL: qué revisar, en qué condiciones, valor esperado y norma. No incluyas nombres, documentos, códigos de empleado ni valores propios del caso.
Responde SOLO con un objeto JSON:
{{"name": "título corto", "description": "lección en lenguaje claro", "expected_behavior": "qué debe revisar la IA",
  "legal_ref": "norma", "concept_codes": ["cesantias|intereses|prima|vacaciones|indemnizacion"],
  "event_types": ["salary_change|unpaid_leave|maternity|sickness|vacation|retirement|integral|apprentice|variable"],
  "proposed_condition": "condición verificable con los campos de la línea si se volviera regla",
  "proposed_threshold": 0}}"""


def _md(text):
    if _markdown:
        return Markup(_markdown(text or '', extras=['tables', 'fenced-code-blocks', 'strike']))
    return _simple_markdown(text or '')


def _simple_markdown(text):
    """Paragraphs, lists and bold, for servers without markdown2."""
    def inline(value):
        value = str(escape(value))
        value = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', value)
        return re.sub(r'(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])', r'<em>\1</em>', value)
    html, items, kind = [], [], None

    def close_list():
        nonlocal items, kind
        if items:
            html.append(f'<{kind}>' + ''.join(f'<li>{i}</li>' for i in items) + f'</{kind}>')
        items, kind = [], None
    for raw in text.split('\n'):
        line = raw.strip()
        numbered = re.match(r'^\d+[.)]\s+(.*)', line)
        bullet = re.match(r'^[-*]\s+(.*)', line)
        if numbered or bullet:
            new_kind = 'ol' if numbered else 'ul'
            if kind and kind != new_kind:
                close_list()
            kind = new_kind
            items.append(inline((numbered or bullet).group(1)))
            continue
        close_list()
        if line:
            html.append(f'<p>{inline(line)}</p>')
    close_list()
    return Markup(''.join(html))


def _extract_json(text):
    """First JSON object of the text (models sometimes wrap it in a code fence)."""
    if not text:
        return None
    start = text.find('{')
    end = text.rfind('}')
    if start < 0 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except ValueError:
        return None


class Pseudonymizer:
    """Replaces names and identification numbers by EMP-xxxxx and restores them."""

    def __init__(self, env, employees, enabled):
        self.env = env
        self.enabled = enabled
        self.employees = employees

    def label(self, employee):
        if not employee:
            return False
        return f'EMP-{employee.id:05d}' if self.enabled else employee.name

    def _personal_values(self):
        for employee in self.employees:
            for value in (employee.name, employee.identification_id if 'identification_id' in employee._fields else False,
                          employee.partner_id.vat if 'partner_id' in employee._fields else False):
                if value and len(value) >= 4:
                    yield employee, value

    def hide(self, text):
        if not self.enabled or not text:
            return text
        for employee, value in sorted(self._personal_values(), key=lambda item: -len(item[1])):
            text = re.sub(re.escape(value), self.label(employee), text, flags=re.IGNORECASE)
        return text

    def restore(self, text):
        if not self.enabled or not text:
            return text
        names = {f'{e.id:05d}': e.name for e in self.employees}

        def replace(match):
            name = names.get(match.group(1))
            if name is None:
                employee = self.env['hr.employee'].browse(int(match.group(1))).exists()
                name = employee.name if employee else match.group(0)
            return name
        return PSEUDONYM_RE.sub(replace, text)

    def leaked(self, text):
        """Personal values found in a text that was sent to the provider."""
        if not self.enabled or not text:
            return []
        lowered = text.lower()
        return sorted({value for __, value in self._personal_values() if value.lower() in lowered})


class HrProvisionAiThread(models.Model):
    _name = 'hr.provision.ai.thread'
    _description = 'Conversación con la IA sobre provisiones'
    _order = 'id desc'

    name = fields.Char(string='Conversación', compute='_compute_name', store=True)
    review_id = fields.Many2one('hr.provision.review', string='Revisión', required=True, ondelete='cascade', index=True)
    line_id = fields.Many2one('hr.provision.review.line', string='Línea', ondelete='set null', index=True)
    company_id = fields.Many2one(related='review_id.company_id', store=True, index=True)
    user_id = fields.Many2one('res.users', string='Usuario', default=lambda self: self.env.user)
    agent_id = fields.Many2one('ai.agent', string='Proveedor y modelo',
                               default=lambda self: self.env.company.provision_ai_agent_id,
                               help='Agente IA (proveedor y modelo) que responde en esta conversación.')
    message_ids = fields.One2many('hr.provision.ai.message', 'thread_id', string='Mensajes')
    question = fields.Text(string='Pregunta')
    pending = fields.Boolean(string='Esperando respuesta', compute='_compute_pending')
    ai_cron_active = fields.Boolean(related='review_id.ai_cron_active')

    @api.depends('review_id', 'line_id')
    def _compute_name(self):
        for thread in self:
            thread.name = thread.line_id.display_name if thread.line_id else thread.review_id.name

    def _compute_pending(self):
        pending = self.env['hr.provision.ai.request'].search(
            [('thread_id', 'in', self.ids), ('state', 'in', ('queued', 'running'))])
        for thread in self:
            thread.pending = bool(pending.filtered(lambda r, t=thread: r.thread_id == t))

    @api.model
    def _get_or_create(self, review, line):
        thread = self.search([('review_id', '=', review.id), ('line_id', '=', line.id or False),
                              ('user_id', '=', self.env.uid)], limit=1)
        return thread or self.create({'review_id': review.id, 'line_id': line.id or False})

    def _action_open(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Chat IA · %s', self.name),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'current',
        }

    def action_ask(self):
        self.ensure_one()
        question = (self.question or '').strip()
        if not question:
            raise UserError(_("Escriba la pregunta."))
        request = self.env['hr.provision.ai.request']._enqueue(
            'chat', self.review_id, line=self.line_id, thread=self, prompt=question, agent=self.agent_id)
        self.env['hr.provision.ai.message'].create({
            'thread_id': self.id, 'role': 'user', 'content': question, 'request_id': request.id})
        self.question = False
        return True

    def action_refresh(self):
        return True

    def action_answer_now(self):
        """Answer the queued questions in this request, when the background job is not available."""
        self.ensure_one()
        self.env['hr.provision.ai.request'].search(
            [('thread_id', '=', self.id), ('state', '=', 'queued')]).action_process_now()
        return True


class HrProvisionAiMessage(models.Model):
    _name = 'hr.provision.ai.message'
    _description = 'Mensaje de la conversación con la IA'
    _order = 'thread_id, id'

    thread_id = fields.Many2one('hr.provision.ai.thread', string='Conversación', required=True, ondelete='cascade',
                                index=True)
    review_id = fields.Many2one(related='thread_id.review_id', store=True)
    company_id = fields.Many2one(related='thread_id.company_id', store=True)
    role = fields.Selection(MESSAGE_ROLES, string='Rol', required=True)
    content = fields.Text(string='Mensaje')
    content_html = fields.Html(string='Contenido', compute='_compute_content_html', sanitize=True)
    user_id = fields.Many2one('res.users', string='Usuario', default=lambda self: self.env.user)
    request_id = fields.Many2one('hr.provision.ai.request', string='Consulta', ondelete='set null')
    llm_model = fields.Char(related='request_id.llm_model')
    create_date = fields.Datetime(string='Fecha')

    def _compute_content_html(self):
        for message in self:
            message.content_html = _md(message.content)

    def action_wrong_explanation(self):
        self.ensure_one()
        return self.env['hr.provision.lesson.wizard']._action_open(
            'wrong_explanation', line=self.thread_id.line_id, message=self)


class HrProvisionAiRequest(models.Model):
    _name = 'hr.provision.ai.request'
    _description = 'Consulta a la IA de provisiones'
    _order = 'id desc'

    name = fields.Char(string='Consulta', compute='_compute_name')
    kind = fields.Selection(REQUEST_KINDS, string='Tipo', required=True)
    state = fields.Selection(REQUEST_STATES, string='Estado', default='queued', required=True, index=True)
    review_id = fields.Many2one('hr.provision.review', string='Revisión', ondelete='cascade', index=True)
    line_id = fields.Many2one('hr.provision.review.line', string='Línea', ondelete='set null')
    thread_id = fields.Many2one('hr.provision.ai.thread', string='Conversación', ondelete='set null')
    lesson_id = fields.Many2one('hr.provision.ai.lesson', string='Lección', ondelete='set null')
    company_id = fields.Many2one('res.company', string='Compañía', required=True, index=True,
                                 default=lambda self: self.env.company)
    user_id = fields.Many2one('res.users', string='Usuario', required=True, default=lambda self: self.env.user)
    agent_id = fields.Many2one('ai.agent', string='Agente pedido')
    used_agent_id = fields.Many2one('ai.agent', string='Agente que respondió', readonly=True)
    provider = fields.Char(string='Proveedor', readonly=True)
    llm_model = fields.Char(string='Modelo', readonly=True)
    prompt = fields.Text(string='Solicitud')
    response = fields.Text(string='Respuesta')
    error = fields.Text(string='Error')
    attempts = fields.Text(string='Intentos', help='Proveedores intentados y su resultado.')
    payload_sent = fields.Text(string='Datos enviados',
                               help='Contexto, solicitud y resultados de herramientas tal como se enviaron al proveedor.')
    tool_calls = fields.Text(string='Herramientas llamadas (JSON)')
    anonymized = fields.Boolean(string='Seudónimos activos', readonly=True)
    personal_data_found = fields.Text(string='Datos personales detectados en lo enviado', readonly=True)
    input_tokens = fields.Integer(string='Tokens de entrada')
    cached_tokens = fields.Integer(string='Tokens en caché')
    output_tokens = fields.Integer(string='Tokens de salida')
    cost = fields.Float(string='Costo estimado (USD)', digits=(16, 4))
    date_start = fields.Datetime(string='Inicio')
    date_end = fields.Datetime(string='Fin')
    lesson_ids = fields.Many2many('hr.provision.ai.lesson', string='Lecciones enviadas')

    def _compute_name(self):
        kinds = dict(REQUEST_KINDS)
        for request in self:
            request.name = f"{kinds.get(request.kind)} · {request.review_id.name or ''}"

    # ------------------------------------------------------------------
    # Queue
    # ------------------------------------------------------------------

    @api.model
    def _enqueue(self, kind, review, line=None, thread=None, prompt=None, agent=None, lesson=None):
        company = review.company_id if review else self.env.company
        if not (agent or company.provision_ai_agent_id):
            raise UserError(_("Configure el agente IA de la revisión de provisiones en Ajustes de Nómina."))
        if line and not thread and kind == 'explain':
            thread = self.env['hr.provision.ai.thread']._get_or_create(review, line)
        if kind == 'explain':
            self.env['hr.provision.ai.message'].create({
                'thread_id': thread.id, 'role': 'user',
                'content': _('Explica la diferencia de esta línea.')})
        request = self.create({
            'kind': kind,
            'review_id': review.id if review else False,
            'line_id': line.id if line else False,
            'thread_id': thread.id if thread else False,
            'lesson_id': lesson.id if lesson else False,
            'company_id': company.id,
            'prompt': prompt,
            'agent_id': (agent or company.provision_ai_agent_id).id,
        })
        if kind == 'explain':
            thread.message_ids.filtered(lambda m: not m.request_id).write({'request_id': request.id})
        self.env.ref('odone_payroll_provision_review.ir_cron_provision_ai_requests')._trigger()
        return request

    def _cron_process(self):
        deadline = time.monotonic() + CRON_TIME_BUDGET
        while time.monotonic() < deadline:
            request = self.search([('state', '=', 'queued')], order='id', limit=1)
            if not request:
                return
            request.state = 'running'
            request.date_start = fields.Datetime.now()
            self.env.cr.commit()
            user_request = request.with_user(request.user_id).with_company(request.company_id)
            try:
                user_request._run()
                self.env.cr.commit()
            except Exception as e:  # noqa: BLE001 - one request must not block the queue
                self.env.cr.rollback()
                _logger.exception("Provision AI request %s failed", request.id)
                request.sudo().write({'state': 'error', 'error': str(e), 'date_end': fields.Datetime.now()})
                request._post_error(str(e))
                self.env.cr.commit()

    def action_retry(self):
        self.filtered(lambda r: r.state in ('error', 'blocked')).write({'state': 'queued', 'error': False})
        self.env.ref('odone_payroll_provision_review.ir_cron_provision_ai_requests')._trigger()

    def action_process_now(self):
        """Process the request in the current transaction (tests and administrators)."""
        for request in self.filtered(lambda r: r.state == 'queued'):
            request.write({'state': 'running', 'date_start': fields.Datetime.now()})
            try:
                request._run()
            except Exception as e:  # noqa: BLE001
                request.write({'state': 'error', 'error': str(e), 'date_end': fields.Datetime.now()})
                request._post_error(str(e))

    # ------------------------------------------------------------------
    # Budget
    # ------------------------------------------------------------------

    def _month_spent(self, company):
        start = fields.Datetime.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        data = self.sudo()._read_group(
            [('company_id', '=', company.id), ('date_end', '>=', start), ('state', '=', 'done')], [], ['cost:sum'])
        return data[0][0] or 0.0

    def _check_budget(self):
        company = self.company_id
        budget = company.provision_ai_monthly_budget
        if not budget:
            return True
        spent = self._month_spent(company)
        if spent >= budget:
            self.write({'state': 'blocked', 'error': _(
                'Presupuesto mensual de IA agotado: %(spent).2f de %(budget).2f USD.', spent=spent, budget=budget),
                'date_end': fields.Datetime.now()})
            self._notify(_('Presupuesto de IA agotado'), self.error, 'danger', sticky=True)
            if self.thread_id:
                self._post_error(self.error)
            return False
        if spent >= budget * BUDGET_ALERT_RATIO:
            self._notify(_('Presupuesto de IA'), _('Lleva %(spent).2f de %(budget).2f USD este mes.',
                                                   spent=spent, budget=budget), 'warning')
        return True

    # ------------------------------------------------------------------
    # Run
    # ------------------------------------------------------------------

    def _pseudonymizer(self):
        review = self.review_id
        employees = review.line_ids.employee_id if review else self.env['hr.employee']
        return Pseudonymizer(self.env, employees, self.company_id.provision_ai_pseudonymize)

    def _agents(self):
        company = self.company_id
        agents = self.agent_id | company.provision_ai_agent_id | company.provision_ai_fallback_agent_ids
        ordered = self.env['ai.agent']
        for agent in [self.agent_id, company.provision_ai_agent_id] + list(company.provision_ai_fallback_agent_ids):
            if agent and agent not in ordered:
                ordered |= agent
        return ordered or agents

    def _system_context(self, pseudo):
        review = self.review_id
        lines = [
            _('Revisión %(name)s de la compañía %(company)s, del %(from)s al %(to)s (fecha de corte).',
              name=review.name, company=review.company_id.name, **{'from': review.date_from, 'to': review.date_to}),
            _('Modelo de provisión de la nómina: %s.', dict(review._fields['provision_model'].selection).get(
                review.provision_model) or '-'),
            _('Tolerancias: %(amount)s pesos y %(pct)s %%.', amount=review.tolerance_amount, pct=review.tolerance_pct),
            _('Los empleados aparecen con un código EMP-xxxxx: úsalo tal cual, no intentes averiguar el nombre.')
            if pseudo.enabled else '',
            _('Solo puedes consultar esta revisión, con las herramientas. Nunca crees, modifiques ni publiques '
              'provisiones o asientos: solo propones; el ajuste lo genera la nómina y lo aprueba un usuario.'),
        ]
        lessons = self.env['hr.provision.ai.lesson']._select_for_lines(
            review.company_id, self.line_id or review.line_ids, review.company_id.provision_ai_max_lessons or 10)
        if lessons:
            lines.append(_('Lecciones aprendidas aprobadas (aplícalas y di en lessons_applied si las aplicaste):'))
            for lesson in lessons:
                lines.append(f"- [lección {lesson.id}] {lesson.name}: {lesson.description or ''} "
                             f"Esperado: {lesson.expected_behavior or '-'} Norma: {lesson.legal_ref or '-'}")
            for lesson in lessons.sudo():
                lesson.times_applied += 1
        self.lesson_ids = lessons
        return '\n'.join(line for line in lines if line)

    def _build_prompt(self, pseudo):
        if self.kind == 'analyze':
            return ANALYZE_PROMPT
        if self.kind == 'explain':
            return EXPLAIN_PROMPT.format(line_id=self.line_id.id)
        if self.kind == 'chat':
            prompt = pseudo.hide(self.prompt or '')
            if self.line_id:
                prompt = _('Sobre la línea %(id)s (%(employee)s, %(concept)s): %(question)s', id=self.line_id.id,
                           employee=pseudo.label(self.line_id.employee_id), concept=self.line_id.concept_id.name,
                           question=prompt)
            return prompt + CHAT_PROMPT_SUFFIX
        if self.kind == 'lesson_draft':
            lesson = self.lesson_id
            context = ''
            line = lesson.example_line_id
            if line:
                context = _('Caso: concepto %(concept)s, tipo de salario %(wage)s, modelo %(model)s, contrato %(ctype)s.',
                            concept=line.concept_id.name, wage=line.wage_type, model=line.provision_model,
                            ctype=line.contract_type_id.display_name or '-')
            kinds = dict(self.env['hr.provision.ai.lesson']._fields['kind'].selection)
            return LESSON_PROMPT.format(kind=kinds.get(lesson.kind), report=pseudo.hide(lesson.user_report or ''),
                                        context=context)
        raise UserError(_("Tipo de consulta desconocido."))

    def _history(self, pseudo):
        if self.kind != 'chat' or not self.thread_id:
            return []
        messages = self.thread_id.message_ids.filtered(
            lambda m: m.role in ('user', 'assistant') and m.request_id != self)[-10:]
        return [{'role': m.role, 'content': pseudo.hide(m.content or '')} for m in messages]

    def _run(self):
        self.ensure_one()
        if not self._check_budget():
            return
        pseudo = self._pseudonymizer()
        tool_log = []
        system = self._system_context(pseudo) if self.review_id else ''
        prompt = self._build_prompt(pseudo)
        history = self._history(pseudo)
        attempts = []
        responses = None
        usage = {}
        used_agent = self.env['ai.agent']
        for agent in self._agents():
            context = dict(self.env.context, provision_ai_request_id=self.id, provision_ai_tool_log=tool_log,
                           provision_ai_pseudonymizer=pseudo)
            started = time.monotonic()
            try:
                with collect_usage() as collector:
                    responses = agent.with_context(context)._generate_response(
                        prompt, chat_history=history, extra_system_context=system)
                usage = collector
                used_agent = agent
                attempts.append(f"{agent.sudo().llm_model}: OK ({time.monotonic() - started:.1f}s)")
                break
            except Exception as e:  # noqa: BLE001 - try the next provider
                _logger.warning("Provision AI request %s: agent %s failed: %s", self.id, agent.id, e)
                attempts.append(f"{agent.sudo().llm_model}: ERROR {e}")
                tool_log.clear()
        payload = '\n\n'.join(filter(None, [
            '[SYSTEM]\n' + system,
            '[HISTORY]\n' + json.dumps(history, ensure_ascii=False) if history else '',
            '[PROMPT]\n' + prompt,
            '[TOOLS]\n' + json.dumps(tool_log, ensure_ascii=False, default=str) if tool_log else '',
        ]))
        vals = {
            'attempts': '\n'.join(attempts),
            'payload_sent': payload,
            'tool_calls': json.dumps(tool_log, ensure_ascii=False, default=str),
            'anonymized': pseudo.enabled,
            'personal_data_found': ', '.join(pseudo.leaked(payload)) or False,
        }
        if responses is None:
            vals.update(state='error', error=_('Ningún proveedor respondió.\n%s', '\n'.join(attempts)),
                        date_end=fields.Datetime.now())
            self.write(vals)
            self._post_error(vals['error'])
            return
        text = pseudo.restore('\n'.join(r for r in responses if isinstance(r, str)))
        sudo_agent = used_agent.sudo()
        cost = ((usage.get('input_tokens', 0) * (sudo_agent.provision_price_input or 0.0))
                + (usage.get('output_tokens', 0) * (sudo_agent.provision_price_output or 0.0))) / 1_000_000
        vals.update({
            'state': 'done',
            'response': text,
            'used_agent_id': used_agent.id,
            'llm_model': usage.get('model') or sudo_agent.llm_model,
            'provider': sudo_agent._get_provider(),
            'input_tokens': usage.get('input_tokens', 0),
            'cached_tokens': usage.get('cached_tokens', 0),
            'output_tokens': usage.get('output_tokens', 0),
            'cost': cost,
            'date_end': fields.Datetime.now(),
        })
        self.write(vals)
        getattr(self, f'_apply_{self.kind}')(text, pseudo)

    # ------------------------------------------------------------------
    # Results
    # ------------------------------------------------------------------

    def _apply_analyze(self, text, pseudo):
        review = self.review_id
        data = _extract_json(text) or {}
        summary = data.get('summary') or text
        findings = data.get('findings') or []
        Issue = self.env['hr.provision.review.issue'].with_context(provision_unlock=True)
        Lesson = self.env['hr.provision.ai.lesson'].sudo()
        review.with_context(provision_unlock=True).issue_ids.filtered(
            lambda i: i.origin == 'ai' and i.state == 'open').unlink()
        issue_vals = []
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            line = self.env['hr.provision.review.line'].browse(finding.get('line_id') or 0).exists()
            if line and line.review_id != review:
                line = self.env['hr.provision.review.line']
            lesson = Lesson.browse(finding.get('lesson_id') or 0).exists()
            if lesson:
                lesson.hits += 1
            severity = finding.get('severity') if finding.get('severity') in ('error', 'warning', 'info') else 'info'
            message = pseudo.restore(' — '.join(filter(None, [finding.get('title'), finding.get('probable_cause')])))
            issue_vals.append({
                'review_id': review.id,
                'line_id': line.id or False,
                'rule_code': 'IA',
                'lesson_id': lesson.id or False,
                'severity': severity,
                'message': message or _('Hallazgo de la IA'),
                'expected_value': line.recomputed_obligation if line else 0.0,
                'actual_value': line.closing_balance if line else 0.0,
                'difference': line.diff_recomputed if line else (finding.get('impact') or 0.0),
                'legal_ref': finding.get('legal_ref'),
                'suggested_action': pseudo.restore(finding.get('action') or ''),
                'origin': 'ai',
                'ai_request_id': self.id,
            })
        Issue.create(issue_vals)
        applied = []
        for item in data.get('lessons_applied') or []:
            if isinstance(item, dict):
                lesson = Lesson.browse(item.get('lesson_id') or 0).exists()
                if lesson:
                    applied.append(f"{lesson.name}: {'aplicada' if item.get('applied') else 'no aplicada'} — "
                                   f"{pseudo.restore(item.get('result') or '')}")
        html = _md(summary)
        if applied:
            html += _md(_('**Lecciones aplicadas**') + '\n\n' + '\n'.join(f'- {a}' for a in applied))
        html += _md(_('*%(model)s · %(date)s · pedido por %(user)s*', model=self.llm_model,
                           date=fields.Datetime.to_string(self.date_end), user=self.user_id.name))
        review.with_context(provision_unlock=True).write({
            'ai_summary': html,
            'ai_analysis_date': self.date_end,
            'ai_analysis_user_id': self.user_id.id,
            'ai_analysis_model': self.llm_model,
        })
        review.message_post(body=_("Análisis IA con %(model)s: %(count)s hallazgos.", model=self.llm_model,
                                   count=len(issue_vals)))
        self._notify(_('Análisis IA listo'), _('%(name)s: %(count)s hallazgos.', name=review.name,
                                                 count=len(issue_vals)))

    def _apply_explain(self, text, pseudo):
        self._post_answer(text)

    def _apply_chat(self, text, pseudo):
        self._post_answer(text)

    def _post_answer(self, text):
        thread = self.thread_id
        if not thread:
            return
        self.env['hr.provision.ai.message'].create({
            'thread_id': thread.id, 'role': 'assistant', 'content': text, 'request_id': self.id,
            'user_id': self.user_id.id})
        self._notify(_('Respuesta de la IA'), _('Ya está la respuesta en %s.', thread.name))

    def _apply_lesson_draft(self, text, pseudo):
        lesson = self.lesson_id.sudo()
        data = _extract_json(text) or {}
        if not data:
            lesson.write({'drafting': False})
            lesson.message_post(body=_("La IA no devolvió una lección válida; redáctela a mano."))
            return
        concepts = self.env['hr.provision.concept'].search([('code', 'in', data.get('concept_codes') or [])])
        events = [e for e in data.get('event_types') or [] if isinstance(e, str)]
        lesson.write({
            'name': (data.get('name') or lesson.name)[:200],
            'description': data.get('description') or lesson.description,
            'expected_behavior': data.get('expected_behavior') or lesson.expected_behavior,
            'legal_ref': data.get('legal_ref') or lesson.legal_ref,
            'concept_ids': [(6, 0, concepts.ids)] if concepts else [(6, 0, lesson.concept_ids.ids)],
            'event_types': ','.join(events) or lesson.event_types,
            'proposed_condition': data.get('proposed_condition'),
            'proposed_threshold': data.get('proposed_threshold') or 0.0,
            'drafting': False,
        })
        lesson.message_post(body=_("Lección redactada por la IA (%s). Revísela y envíela a aprobación.", self.llm_model))
        self._notify(_('Lección redactada'), lesson.name)

    def _post_error(self, error):
        if self.thread_id:
            self.env['hr.provision.ai.message'].sudo().create({
                'thread_id': self.thread_id.id, 'role': 'error', 'content': error, 'request_id': self.id,
                'user_id': self.user_id.id})
        if self.lesson_id:
            self.lesson_id.sudo().drafting = False
        self._notify(_('Consulta IA'), error, 'danger', sticky=True)

    def _notify(self, title, message, notification_type='success', sticky=False):
        self.user_id._bus_send('simple_notification', {
            'title': title, 'message': message, 'type': notification_type, 'sticky': sticky})
