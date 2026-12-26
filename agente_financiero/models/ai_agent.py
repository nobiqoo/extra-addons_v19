# -*- coding: utf-8 -*-
"""
Agente Financiero agent on top of the standard AI agents (OpenAI, Gemini or Claude).

* Monthly limit of questions per company and per user (cost control).
* Validator: every number of the answer must match a number returned by a tool in
  the same turn; otherwise the answer is regenerated once and, if it still fails,
  the unverified figures are flagged at the end of the message.
* Audit: question, tools, parameters, results, answer, provider, model and tokens.
"""
import re
import time
import uuid

from odoo import _, api, fields, models
from odoo.tools import html2plaintext

from .gf_tools import add_months, month_start

# Mark of the questions dictated in the chat (static/src/voice): the answer is read aloud
VOICE_MARK = '🎤'
NUMBER_RE = re.compile(
    r'(?<![\w/])(-?\d[\d.,]*)\s*(mil\s+millones|mil\s*M\b|millones|millón|mill\.?|MM\b|M\b|mil\b|%)?',
    re.IGNORECASE)
SCALES = {'mil millones': 1e9, 'mil m': 1e9, 'millones': 1e6, 'millón': 1e6, 'mill': 1e6, 'mill.': 1e6,
          'mm': 1e6, 'm': 1e6, 'mil': 1e3}


def _interpretations(token):
    """Possible values of a number written in Spanish or English format, with their precision."""
    token = token.strip('.,')
    results = []
    candidates = set()
    if ',' in token and '.' in token:
        if token.rfind(',') > token.rfind('.'):
            candidates.add((token.replace('.', '').replace(',', '.'), len(token) - token.rfind(',') - 1))
        else:
            candidates.add((token.replace(',', ''), len(token) - token.rfind('.') - 1))
    elif ',' in token:
        candidates.add((token.replace(',', '.'), len(token) - token.rfind(',') - 1) if token.count(',') == 1 else
                       (token.replace(',', ''), 0))
        if re.fullmatch(r'-?\d{1,3}(,\d{3})+', token):
            candidates.add((token.replace(',', ''), 0))
    elif '.' in token:
        if re.fullmatch(r'-?\d{1,3}(\.\d{3})+', token):
            candidates.add((token.replace('.', ''), 0))
        if token.count('.') == 1:
            candidates.add((token, len(token) - token.rfind('.') - 1))
    else:
        candidates.add((token, 0))
    for text, decimals in candidates:
        try:
            results.append((abs(float(text)), decimals))
        except ValueError:
            continue
    return results


def extract_numbers(text):
    """[(value, tolerance, raw)] of the figures in a text."""
    found = []
    for match in NUMBER_RE.finditer(text or ''):
        raw, suffix = match.group(1), (match.group(2) or '').lower().strip()
        scale = 1.0
        if suffix and suffix != '%':
            key = re.sub(r'\s+', ' ', suffix)
            scale = SCALES.get(key, SCALES.get(key.rstrip('.'), 1.0))
        options = []
        for value, decimals in _interpretations(raw):
            options.append((value * scale, 0.5 * 10 ** -decimals * scale))
        if options:
            found.append((options, raw + (f' {suffix}' if suffix else '')))
    return found


def _collect_numbers(value, bag):
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        bag.add(abs(float(value)))
        if abs(value) < 10:
            bag.add(abs(float(value)) * 100)
    elif isinstance(value, str):
        for options, _raw in extract_numbers(value):
            for number, _tol in options:
                bag.add(number)
    elif isinstance(value, dict):
        for item in value.values():
            _collect_numbers(item, bag)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect_numbers(item, bag)


def unverified_numbers(answer, tool_results, prompt=''):
    """Figures of the answer that no tool returned (ignores list numbers, years and the user's own numbers)."""
    bag = set()
    _collect_numbers(tool_results, bag)
    _collect_numbers(prompt, bag)
    today = fields.Date.today()
    bag.update({float(today.year), float(today.year - 1), float(today.year + 1)})
    missing = []
    for options, raw in extract_numbers(answer):
        values = [v for v, _t in options]
        if all(v <= 12 and float(v).is_integer() for v in values):
            continue  # list numbers, months, counts
        if all(1990 <= v <= 2100 and float(v).is_integer() for v in values):
            continue  # years
        ok = any(abs(v - n) <= max(tol, 0.006 * n, 0.011) for v, tol in options for n in bag)
        if not ok:
            missing.append(raw)
    return missing


class AiAgent(models.Model):
    _inherit = 'ai.agent'

    gf_financial_agent = fields.Boolean(
        string='Agente Agente Financiero',
        help='Aplica el límite de consumo, el validador de cifras y la auditoría del Agente Financiero.')

    def _gf_limit_message(self):
        company = self.env.company
        Log = self.env['gf.ai.log']
        if company.gf_ai_limit_company and Log._month_count(company) >= company.gf_ai_limit_company:
            return _("La compañía alcanzó el límite de %s preguntas de este mes al Agente Financiero. "
                     "Un administrador puede ampliarlo en Ajustes.", company.gf_ai_limit_company)
        if company.gf_ai_limit_user and Log._month_count(company, self.env.user) >= company.gf_ai_limit_user:
            return _("Alcanzaste tu límite de %s preguntas de este mes al Agente Financiero.", company.gf_ai_limit_user)
        return None

    @api.model
    def _gf_link_topics(self):
        """The agent record is noupdate: give it the topics of the module it does not have yet."""
        topic = self.env.ref('agente_financiero.ai_topic_gf_informes', raise_if_not_found=False)
        agent = self.env.ref('agente_financiero.ai_agent_agente_financiero', raise_if_not_found=False)
        if topic and agent and topic not in agent.topic_ids:
            agent.topic_ids = [(4, topic.id)]

    @api.model
    def _gf_voice_session_info(self):
        """Voice settings of the web client: partners of the agents that accept voice and language."""
        if not self.env.user.has_group('agente_financiero.group_gf_user'):
            return False
        agents = self.sudo().search([('gf_financial_agent', '=', True)])
        # The agent always answers in Spanish: dictation and voice follow the user only within Spanish
        lang = self.env.user.lang or ''
        return {
            'partner_ids': agents.partner_id.ids,
            'lang': lang.replace('_', '-') if lang.startswith('es') else 'es-CO',
            'mark': VOICE_MARK,
        }

    def _gf_extra_context(self):
        company = self.env.company
        today = fields.Date.context_today(self)
        return _(
            "Compañía activa: %(c)s (moneda %(cur)s). Fecha de hoy: %(d)s. Último mes cerrado: %(m)s. "
            "Usa períodos en formato AAAA-MM.", c=company.name, cur=company.currency_id.name,
            d=fields.Date.to_string(today), m=add_months(month_start(today), -1).strftime('%Y-%m'))

    def _generate_response(self, prompt, chat_history=None, extra_system_context=""):
        if not self.gf_financial_agent or self.env.context.get('gf_in_turn'):
            return super()._generate_response(prompt, chat_history=chat_history,
                                              extra_system_context=extra_system_context)
        if not self.env.user.has_group('agente_financiero.group_gf_user'):
            return [_("No tienes permiso para consultar al Agente Financiero. Pide acceso a un administrador.")]
        limit = self._gf_limit_message()
        if limit:
            return [limit]
        start = time.perf_counter()
        collector, usage = [], {}
        conversation = self.env.context.get('discuss_channel')
        agent = self.with_context(gf_in_turn=True, gf_tool_results=collector, ai_usage_collector=usage,
                                  gf_turn=uuid.uuid4().hex[:12],
                                  gf_conversation=f'discuss.channel,{conversation.id}' if conversation else False)
        extra = (extra_system_context or '') + '\n\n' + agent._gf_extra_context()
        question = html2plaintext(prompt or '') if '<' in (prompt or '') else (prompt or '')
        if question.lstrip().startswith(VOICE_MARK):
            extra += '\n\n' + _(
                "La pregunta llegó por voz y tu respuesta se leerá en voz alta: responde en un párrafo corto "
                "de máximo cinco frases, sin tablas, viñetas, títulos ni enlaces, y di las cifras como se "
                "pronuncian (por ejemplo «1.204 millones de pesos»). Si hace falta más detalle, ofrece "
                "mostrarlo por escrito.")
        error, response, missing = None, [], []
        try:
            response = super(AiAgent, agent)._generate_response(prompt, chat_history=chat_history,
                                                                extra_system_context=extra)
            text = '\n'.join(response or [])
            missing = unverified_numbers(text, collector, prompt) if collector else []
            if missing:
                retry = extra + '\n\n' + _(
                    "VALIDACIÓN: tu respuesta anterior tenía cifras que ninguna herramienta devolvió (%s). "
                    "Responde de nuevo usando solo cifras devueltas por las herramientas, tal como vienen; "
                    "si necesitas otro cálculo, llama la herramienta que lo hace.", ', '.join(missing[:10]))
                response = super(AiAgent, agent)._generate_response(prompt, chat_history=chat_history,
                                                                    extra_system_context=retry)
                missing = unverified_numbers('\n'.join(response or []), collector, prompt)
            if missing and response:
                response[-1] += '\n\n' + _("⚠️ Cifras no verificadas contra el motor financiero: %s. "
                                           "Confírmalas en el tablero antes de decidir.", ', '.join(missing[:10]))
            return response
        except Exception as e:
            error = str(e)
            raise
        finally:
            agent.env['gf.ai.log'].sudo().create({
                'kind': 'turn', 'user_id': self.env.uid, 'company_id': self.env.company.id,
                'conversation': agent.env.context.get('gf_conversation') or False,
                'turn': agent.env.context.get('gf_turn'),
                'request': html2plaintext(prompt or '')[:5000] if '<' in (prompt or '') else (prompt or '')[:5000],
                'result': '\n\n'.join(response or [])[:20000], 'error': error or False,
                'duration_ms': int((time.perf_counter() - start) * 1000),
                'provider': self._get_provider() if self.llm_model else False, 'llm_model': self.llm_model,
                'input_tokens': usage.get('input_tokens', 0), 'output_tokens': usage.get('output_tokens', 0),
                'validation': 'na' if not collector else ('warning' if missing else 'ok'),
                'unverified': ', '.join(missing) or False,
            })
