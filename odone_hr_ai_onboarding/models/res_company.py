# -*- coding: utf-8 -*-
import json
import os
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.ai.utils.ai_logging import ai_response_logging, get_ai_logging_session
from odoo.addons.ai.utils.llm_api_service import LLMApiService
from odoo.addons.ai.utils.llm_providers import TEMPERATURE_MAP

# Providers of the AI app of Odoo: (provider, system parameter, environment variable)
ODOO_PROVIDERS = [
    ('openai', 'ai.openai_key', 'ODOO_AI_CHATGPT_TOKEN'),
    ('google', 'ai.google_key', 'ODOO_AI_GEMINI_TOKEN'),
    ('anthropic', 'ai.anthropic_key', 'ODOO_AI_ANTHROPIC_TOKEN'),
]
DEFAULT_MODEL = 'claude-sonnet-5-5'


def parse_json(text):
    """JSON of the answer, also when the model wraps it in ```json fences or in a sentence."""
    text = (text or '').strip()
    fenced = re.search(r'```(?:json)?\s*(.*?)```', text, re.S)
    if fenced:
        text = fenced.group(1).strip()
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find('{'), text.rfind('}')
        if start != -1 and end > start:
            return json.loads(text[start:end + 1])
        raise


class ResCompany(models.Model):
    _inherit = 'res.company'

    hr_ai_onboarding_agent_id = fields.Many2one(
        'ai.agent', 'Agente de vinculación',
        default=lambda self: self.env.ref('odone_hr_ai_onboarding.ai_agent_hr_onboarding', raise_if_not_found=False),
        help='Agente de IA que lee la hoja de vida y los soportes. Su modelo define el proveedor (Claude por defecto).')
    hr_ai_onboarding_threshold = fields.Float(
        'Umbral de confianza', default=0.8,
        help='Los campos propuestos con una confianza menor se resaltan en la revisión.')
    hr_ai_onboarding_stage_id = fields.Many2one(
        'hr.recruitment.stage', 'Completar con IA desde la etapa',
        help='El botón aparece en la postulación desde esta etapa (por su secuencia). Vacío: en todas las etapas.')

    @api.model
    def _hr_ai_onboarding_set_default_model(self):
        """On install, the agent runs on Claude when its provider (ai_anthropic) is installed."""
        agent = self.env.ref('odone_hr_ai_onboarding.ai_agent_hr_onboarding', raise_if_not_found=False)
        if agent and DEFAULT_MODEL in dict(agent._fields['llm_model']._description_selection(self.env)):
            agent.llm_model = DEFAULT_MODEL

    @api.model
    def _hr_ai_onboarding_set_default_agent(self):
        """Companies created before the module get the agent."""
        agent = self.env.ref('odone_hr_ai_onboarding.ai_agent_hr_onboarding', raise_if_not_found=False)
        if agent:
            self.search([('hr_ai_onboarding_agent_id', '=', False)]).write({'hr_ai_onboarding_agent_id': agent.id})

    def _hr_ai_onboarding_agent(self):
        self.ensure_one()
        return self.hr_ai_onboarding_agent_id or self.env.ref(
            'odone_hr_ai_onboarding.ai_agent_hr_onboarding', raise_if_not_found=False)

    def _hr_ai_onboarding_request(self, prompt, files=None, schema=None):
        """Ask the onboarding agent. Returns (answer, tokens, model); raises UserError if it cannot."""
        self.ensure_one()
        agent = self._hr_ai_onboarding_agent()
        if not agent:
            raise UserError(_('No hay agente de vinculación configurado (Ajustes › Reclutamiento).'))
        provider = agent._get_provider()
        params = self.env['ir.config_parameter'].sudo()
        if not any(key == provider and (params.get_param(param) or os.getenv(env_var))
                   for key, param, env_var in ODOO_PROVIDERS):
            raise UserError(_('El agente %(agent)s usa %(provider)s, pero Odoo no tiene la llave de ese proveedor '
                              '(Ajustes › Inteligencia artificial).', agent=agent.name, provider=provider))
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
        return (parse_json(text) if schema else text), tokens, agent.llm_model
