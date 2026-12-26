# -*- coding: utf-8 -*-
"""
Calls to the AI, whatever the provider. Each task of the assistant (concept review,
municipal statutes, filed form check) has its own ai.agent, chosen per company: the
agent's model decides the provider (OpenAI, Google, or Anthropic with ai_anthropic).
Every call is logged with its tokens, read from the standard ai logging session, which
all providers fill in.
"""
import json
import logging
import os
import time

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.ai.utils.ai_logging import ai_response_logging, get_ai_logging_session
from odoo.addons.ai.utils.llm_api_service import LLMApiService
from odoo.addons.ai.utils.llm_providers import TEMPERATURE_MAP

_logger = logging.getLogger(__name__)

AGENT_ROLES = [
    ('review', 'Revisión de conceptos'),
    ('statute', 'Estatutos municipales'),
    ('filing', 'Formulario presentado'),
]
# Config field of the agent of each role
ROLE_FIELDS = {'review': 'review_agent_id', 'statute': 'statute_agent_id', 'filing': 'filing_agent_id'}
# Providers Odoo can be connected to: standard ai (OpenAI, Google) and ai_anthropic (Claude).
# (provider, label, system parameter, environment variable)
PROVIDER_KEYS = [
    ('openai', 'OpenAI (ChatGPT)', 'ai.openai_key', 'ODOO_AI_CHATGPT_TOKEN'),
    ('google', 'Google (Gemini)', 'ai.google_key', 'ODOO_AI_GEMINI_TOKEN'),
    ('anthropic', 'Anthropic (Claude)', 'ai.anthropic_key', 'ODOO_AI_ANTHROPIC_TOKEN'),
]


class TokenLimitReached(UserError):
    """The company reached its token limit: the caller goes on without the AI."""


class L10nCoTaxAiRun(models.Model):
    _name = 'l10n_co.tax.ai.run'
    _description = 'Llamada al agente de impuestos'
    _order = 'id desc'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True, default=lambda self: self.env.company)
    role = fields.Selection(AGENT_ROLES, 'Tarea', required=True, index=True)
    agent_id = fields.Many2one('ai.agent', 'Agente', ondelete='set null')
    provider = fields.Char('Proveedor')
    llm_model = fields.Char('Modelo')
    user_id = fields.Many2one('res.users', 'Usuario', default=lambda self: self.env.user)
    res_model = fields.Char('Modelo del documento')
    res_id = fields.Integer('Documento')
    state = fields.Selection(
        [('done', 'Respondió'), ('error', 'Error'), ('skipped', 'Omitida por límite de tokens')],
        'Estado', required=True, default='done')
    request = fields.Text('Datos de entrada')
    response = fields.Text('Resultado')
    error = fields.Text('Error')
    input_tokens = fields.Integer('Tokens de entrada', aggregator='sum')
    cached_tokens = fields.Integer('Tokens en caché', aggregator='sum')
    output_tokens = fields.Integer('Tokens de salida', aggregator='sum')
    total_tokens = fields.Integer('Tokens', compute='_compute_total_tokens', store=True, aggregator='sum')
    duration = fields.Float('Segundos', aggregator='avg')

    @api.depends('input_tokens', 'output_tokens')
    def _compute_total_tokens(self):
        for run in self:
            run.total_tokens = run.input_tokens + run.output_tokens

    def action_open_document(self):
        self.ensure_one()
        if not self.res_model or not self.res_id:
            return False
        return {'type': 'ir.actions.act_window', 'res_model': self.res_model, 'res_id': self.res_id, 'view_mode': 'form'}

    @api.model
    def _month_tokens(self, company):
        start = fields.Date.context_today(self).replace(day=1)
        groups = self._read_group(
            [('company_id', '=', company.id), ('create_date', '>=', start)], [], ['total_tokens:sum'])
        return groups[0][0] or 0


class L10nCoTaxConfig(models.Model):
    _inherit = 'l10n_co.tax.config'

    review_agent_id = fields.Many2one(
        'ai.agent', 'Agente de revisión de conceptos', tracking=True,
        default=lambda self: self.env.ref('l10n_co_tax_assistant_ai.ai_agent_tax_review', raise_if_not_found=False),
        help='Revisa el concepto tributario de cada línea del periodo y arma el anexo de observaciones.')
    statute_agent_id = fields.Many2one(
        'ai.agent', 'Agente de estatutos municipales', tracking=True,
        default=lambda self: self.env.ref('l10n_co_tax_assistant_ai.ai_agent_tax_statute', raise_if_not_found=False),
        help='Lee el estatuto tributario de un municipio y propone su configuración de ICA y ReteICA.')
    filing_agent_id = fields.Many2one(
        'ai.agent', 'Agente del formulario presentado', tracking=True,
        default=lambda self: self.env.ref('l10n_co_tax_assistant_ai.ai_agent_tax_filing', raise_if_not_found=False),
        help='Compara el PDF oficial presentado contra el borrador aprobado, renglón por renglón.')
    review_agent_model = fields.Char('Proveedor y modelo (revisión)', compute='_compute_agent_models')
    statute_agent_model = fields.Char('Proveedor y modelo (estatutos)', compute='_compute_agent_models')
    filing_agent_model = fields.Char('Proveedor y modelo (formulario)', compute='_compute_agent_models')
    month_tokens = fields.Integer('Tokens usados este mes', compute='_compute_month_tokens')
    openai_connected = fields.Boolean('OpenAI (ChatGPT)', compute='_compute_connections')
    google_connected = fields.Boolean('Google (Gemini)', compute='_compute_connections')
    anthropic_connected = fields.Boolean('Anthropic (Claude)', compute='_compute_connections')

    def _compute_connections(self):
        connected = self._get_connected_providers()
        for config in self:
            for provider, *_rest in PROVIDER_KEYS:
                config[f'{provider}_connected'] = provider in connected

    @api.model
    def _get_connected_providers(self):
        """Providers with an API key, in Settings or in the server environment. The key itself is never read out."""
        params = self.env['ir.config_parameter'].sudo()
        return {provider for provider, _label, param, env_var in PROVIDER_KEYS
                if params.get_param(param) or os.getenv(env_var)}

    def action_open_ai_settings(self):
        """Settings page where the administrator enters the key of each provider."""
        # The three keys are in Settings › AI › Providers (see res_config_settings_views.xml)
        return self.env['ir.actions.act_window']._for_xml_id('ai_app.ai_settings_action')

    @api.depends('review_agent_id.llm_model', 'statute_agent_id.llm_model', 'filing_agent_id.llm_model')
    def _compute_agent_models(self):
        for config in self:
            for role, field_name in ROLE_FIELDS.items():
                config[f'{role}_agent_model'] = config._agent_label(config[field_name])

    def _compute_month_tokens(self):
        Run = self.env['l10n_co.tax.ai.run'].sudo()
        for config in self:
            config.month_tokens = Run._month_tokens(config.company_id)

    @api.model
    def _agent_label(self, agent):
        if not agent:
            return ''
        models_labels = dict(agent._fields['llm_model']._description_selection(self.env))
        try:
            provider = agent._get_provider()
        except UserError:
            provider = '?'
        return '%s · %s' % (provider.capitalize(), models_labels.get(agent.llm_model, agent.llm_model))

    # ── Llamadas ─────────────────────────────────────────────────────────

    def _get_agent(self, role):
        self.ensure_one()
        agent = self[ROLE_FIELDS[role]]
        if not agent:
            raise UserError(_(
                'Elija el agente de "%(role)s" en la configuración del asistente de impuestos.',
                role=dict(AGENT_ROLES)[role]))
        return agent

    def _ai_request(self, role, prompt, files=None, schema=None, record=None, context_message=''):
        """Ask the agent of ``role`` and log the call. Returns the text, or the parsed JSON with ``schema``.

        Raises TokenLimitReached, without calling, once the month's limit is reached.
        """
        self.ensure_one()
        agent = self._get_agent(role)
        provider = agent._get_provider()
        if provider not in self._get_connected_providers():
            raise UserError(_(
                'El agente "%(agent)s" usa %(provider)s, pero Odoo no tiene la llave de ese proveedor. '
                'Pídale al administrador que la registre en Ajustes › Inteligencia artificial, o elija '
                'para el agente un modelo de un proveedor conectado.',
                agent=agent.name, provider=dict((p, label) for p, label, *_r in PROVIDER_KEYS).get(provider, provider)))
        Run = self.env['l10n_co.tax.ai.run'].sudo()
        run_values = {
            'company_id': self.company_id.id, 'role': role, 'agent_id': agent.id, 'llm_model': agent.llm_model,
            'user_id': self.env.user.id, 'res_model': record and record._name, 'res_id': record and record.id,
            'request': prompt[:20000],
        }
        if self.token_limit_month and Run._month_tokens(self.company_id) >= self.token_limit_month:
            Run.create(dict(run_values, state='skipped'))
            raise TokenLimitReached(_('Se alcanzó el límite de tokens del mes de %s.', self.company_id.name))
        run_values['provider'] = provider
        system_prompts = [agent.system_prompt or '']
        if self.knowledge_base:
            system_prompts.append(_('Criterios tributarios de la compañía:\n%s', self.knowledge_base))
        if context_message:
            system_prompts.append(context_message)
        started = time.perf_counter()
        session = {}
        try:
            # request_llm() opens its own logging session and would hide the token usage from us:
            # same call without that wrapper, inside our session
            with ai_response_logging(agent.llm_model):
                session = get_ai_logging_session() or {}
                response = LLMApiService(env=self.env, provider=provider)._request_llm_silent(
                    llm_model=agent.llm_model, system_prompts=system_prompts, user_prompts=[prompt], files=files,
                    schema=schema, temperature=TEMPERATURE_MAP.get(agent.response_style, 0.2))
        except Exception as error:  # noqa: BLE001 - every failure is logged, then re-raised
            Run.create(dict(run_values, state='error', error=str(error)[:4000],
                            duration=time.perf_counter() - started, **self._session_tokens(session)))
            raise
        text = '\n'.join(part for part in response if part)
        Run.create(dict(run_values, response=text[:20000], duration=time.perf_counter() - started,
                        **self._session_tokens(session)))
        if schema:
            try:
                return json.loads(text)
            except ValueError as error:
                raise UserError(_('El agente no devolvió un JSON válido: %s', error)) from error
        return text

    @api.model
    def _session_tokens(self, session):
        return {
            'input_tokens': session.get('real_input_tokens') or 0,
            'cached_tokens': session.get('cached_tokens') or 0,
            'output_tokens': session.get('output_tokens') or 0,
        }

    def action_test_agents(self):
        """Ping every agent of the configuration and report provider, model and answer."""
        self.ensure_one()
        lines, ok = [], True
        for role, label in AGENT_ROLES:
            agent = self[ROLE_FIELDS[role]]
            if not agent:
                lines.append(_('%(role)s: sin agente.', role=label))
                ok = False
                continue
            try:
                answer = self._ai_request(role, _('Responde únicamente con la palabra OK.'))
                lines.append(_('%(role)s: %(model)s respondió "%(answer)s".',
                               role=label, model=self._agent_label(agent), answer=answer.strip()[:40]))
            except Exception as error:  # noqa: BLE001 - shown to the user
                ok = False
                lines.append(_('%(role)s: %(model)s falló: %(error)s', role=label, model=self._agent_label(agent), error=error))
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('Prueba de agentes'), 'message': '\n'.join(lines), 'sticky': True,
                       'type': 'success' if ok else 'warning'},
        }
