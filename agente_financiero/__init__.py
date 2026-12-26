# -*- coding: utf-8 -*-
from . import models
from . import wizards


def _post_init_hook(env):
    """Default homologation for every company and the best available model for the agent."""
    for company in env['res.company'].search([]):
        env['gf.rubro.mapping']._generate_default_mapping(company)
    agent = env.ref('agente_financiero.ai_agent_agente_financiero', raise_if_not_found=False)
    if agent:
        available = dict(agent._fields['llm_model']._description_selection(env))
        if 'claude-sonnet-5-5' in available:
            agent.llm_model = 'claude-sonnet-5-5'
