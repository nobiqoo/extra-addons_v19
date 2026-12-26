# -*- coding: utf-8 -*-
import json
import os

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.ai.utils.ai_logging import ai_response_logging, get_ai_logging_session
from odoo.addons.ai.utils.llm_api_service import LLMApiService
from odoo.addons.ai.utils.llm_providers import TEMPERATURE_MAP

from ..utils import ai_compatible

# Providers of the AI app of Odoo: (provider, label, system parameter, environment variable)
ODOO_PROVIDERS = [
    ('openai', 'OpenAI (ChatGPT)', 'ai.openai_key', 'ODOO_AI_CHATGPT_TOKEN'),
    ('google', 'Google (Gemini)', 'ai.google_key', 'ODOO_AI_GEMINI_TOKEN'),
    ('anthropic', 'Anthropic (Claude)', 'ai.anthropic_key', 'ODOO_AI_ANTHROPIC_TOKEN'),
]


class ResCompany(models.Model):
    _inherit = 'res.company'

    rut_ai_agent_id = fields.Many2one(
        'ai.agent', 'Agente lector de RUT',
        default=lambda self: self.env.ref('odone_partner_rut_ai.ai_agent_partner_rut', raise_if_not_found=False),
        help='Agente que completa los RUT escaneados o los campos que el parser no pudo leer. '
             'Su modelo decide el proveedor: Claude (Anthropic), GPT (OpenAI) o Gemini (Google).')
    rut_ai_connection = fields.Selection(
        [('odoo', 'Agente de IA de Odoo (Claude, ChatGPT o Gemini)'),
         ('compatible', 'Conexión directa a cualquier proveedor (API compatible con OpenAI)')],
        'Conexión de IA para el RUT', default='odoo', required=True,
        help='Agente de IA de Odoo: usa las llaves de Ajustes › Inteligencia artificial. '
             'Conexión directa: DeepSeek, Mistral, Groq, OpenRouter, xAI, Azure OpenAI, Ollama, '
             'o Claude, ChatGPT y Gemini con su propia llave, indicando URL, modelo y llave.')
    rut_ai_provider = fields.Selection(ai_compatible.PROVIDER_SELECTION, 'Proveedor', default='openai')
    rut_ai_base_url = fields.Char('URL de la API', help='Hasta /v1 (sin /chat/completions).')
    rut_ai_model = fields.Char('Modelo', help='Nombre del modelo en el proveedor; para leer fotos debe aceptar imágenes.')
    rut_ai_api_key = fields.Char('Llave de la API', groups='base.group_system', copy=False)
    rut_validity_months = fields.Integer(
        'Vigencia del RUT (meses)', default=12,
        help='Si el PDF del RUT se generó hace más de estos meses, el tercero se crea igual, '
             'pero queda una actividad para pedir el RUT actualizado. 0: sin control.')
    bank_certificate_validity_days = fields.Integer(
        'Vigencia del certificado bancario (días)', default=30,
        help='Si el certificado se expidió hace más de estos días, se avisa al crear la cuenta. 0: sin control.')
    rut_address_format = fields.Boolean(
        'Dar formato a la dirección del RUT', default=True,
        help='El RUT separa con espacios las partes de la dirección: "CR 28   72   61" queda '
             '"CR 28 # 72 - 61".')

    @api.model
    def _rut_set_default_agent(self):
        """Give the RUT agent to the companies without one (companies created before the module)."""
        agent = self.env.ref('odone_partner_rut_ai.ai_agent_partner_rut', raise_if_not_found=False)
        if agent:
            self.search([('rut_ai_agent_id', '=', False)]).write({'rut_ai_agent_id': agent.id})

    def _rut_ai_label(self):
        self.ensure_one()
        if self.rut_ai_connection == 'compatible':
            return dict(ai_compatible.PROVIDER_SELECTION).get(self.rut_ai_provider, ''), self.rut_ai_model or ''
        agent = self._rut_ai_agent()
        provider = agent._get_provider() if agent else ''
        return dict((key, label) for key, label, *_rest in ODOO_PROVIDERS).get(provider, provider), agent.llm_model or ''

    def _rut_ai_agent(self):
        return self.rut_ai_agent_id or self.env.ref('odone_partner_rut_ai.ai_agent_partner_rut', raise_if_not_found=False)

    def _rut_ai_request(self, prompt, files=None, schema=None):
        """Ask the AI configured for the RUT. Returns (answer, tokens); raises UserError if it cannot."""
        self.ensure_one()
        if self.rut_ai_connection == 'compatible':
            company = self.sudo()
            return ai_compatible.request_json(
                company.rut_ai_provider, company.rut_ai_base_url, company.rut_ai_api_key, company.rut_ai_model,
                self._rut_ai_agent().system_prompt if self._rut_ai_agent() else '', prompt, files, schema)
        agent = self._rut_ai_agent()
        if not agent:
            raise UserError(_('No hay agente lector de RUT configurado.'))
        provider = agent._get_provider()
        params = self.env['ir.config_parameter'].sudo()
        if not any(key == provider and (params.get_param(param) or os.getenv(env_var))
                   for key, _label, param, env_var in ODOO_PROVIDERS):
            raise UserError(_('El agente usa %(provider)s, pero Odoo no tiene la llave de ese proveedor '
                              '(Ajustes › Inteligencia artificial).', provider=self._rut_ai_label()[0]))
        session = {}
        try:
            # request_llm() opens its own logging session and would hide the token usage from us
            with ai_response_logging(agent.llm_model):
                session = get_ai_logging_session() or {}
                response = LLMApiService(env=self.env, provider=provider)._request_llm_silent(
                    llm_model=agent.llm_model, system_prompts=[agent.system_prompt or ''],
                    user_prompts=[prompt], files=files, schema=schema,
                    temperature=TEMPERATURE_MAP.get(agent.response_style, 0.2))
        finally:
            tokens = (session.get('real_input_tokens') or 0) + (session.get('output_tokens') or 0)
        text = '\n'.join(part for part in response if part)
        return (ai_compatible.parse_json(text) if schema else text), tokens

    def action_rut_ai_test(self):
        """Ask the configured AI for a tiny JSON and report provider, model and answer."""
        self.ensure_one()
        provider, model = self._rut_ai_label()
        schema = {'type': 'object', 'properties': {'ok': {'type': 'boolean'}}, 'required': ['ok'],
                  'additionalProperties': False}
        try:
            answer, tokens = self._rut_ai_request('Responde solo con el JSON {"ok": true}.', schema=schema)
            ok = isinstance(answer, dict) and answer.get('ok') is True
            message = _('%(provider)s, %(model)s respondió %(answer)s (%(tokens)s tokens).',
                        provider=provider, model=model, answer=json.dumps(answer), tokens=tokens)
        except Exception as error:  # noqa: BLE001 - shown to the administrator
            ok, message = False, _('%(provider)s, %(model)s falló: %(error)s', provider=provider, model=model, error=error)
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('Prueba de la IA del RUT'), 'message': message, 'sticky': not ok,
                       'type': 'success' if ok else 'danger'},
        }
