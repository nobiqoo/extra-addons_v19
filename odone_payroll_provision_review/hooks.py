# -*- coding: utf-8 -*-
# (xml id, name, llm model, USD per million tokens in / out), in order of preference
EXTRA_AGENTS = [
    ('ai_agent_provision_claude', 'Revisor de provisiones (Claude)', 'claude-sonnet-5-5', 3.0, 15.0),
    ('ai_agent_provision_gemini', 'Revisor de provisiones (Gemini)', 'gemini-1.5-flash', 0.3, 2.5),
]


def _post_init_create_agents(env):
    """
    The data file creates the OpenAI agent with the tools of the review. Here it is
    copied for every other provider available in the database (Claude only when
    ai_anthropic is installed). Claude is the default when available; the rest are
    fallbacks.
    """
    openai_agent = env.ref('odone_payroll_provision_review.ai_agent_provision_openai')
    available = {value for value, __ in env['ai.agent']._get_llm_model_selection()}
    agents = {}
    for xml_id, name, llm_model, price_in, price_out in EXTRA_AGENTS:
        if llm_model not in available:
            continue
        agent = openai_agent.copy({
            'name': name,
            'llm_model': llm_model,
            'provision_price_input': price_in,
            'provision_price_output': price_out,
        })
        env['ir.model.data'].create({
            'module': 'odone_payroll_provision_review',
            'name': xml_id,
            'model': 'ai.agent',
            'res_id': agent.id,
            'noupdate': True,
        })
        agents[xml_id] = agent
    default = agents.get('ai_agent_provision_claude') or openai_agent
    fallbacks = (openai_agent | env['ai.agent'].union(*agents.values())) - default
    env['res.company'].search([('provision_ai_agent_id', '=', False)]).write({
        'provision_ai_agent_id': default.id,
        'provision_ai_fallback_agent_ids': [(6, 0, fallbacks.ids)],
    })
