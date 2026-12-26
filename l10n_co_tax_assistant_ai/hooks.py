# -*- coding: utf-8 -*-
# Modelo inicial de cada agente: Claude (ai_anthropic es dependencia); el cliente lo cambia después.
PREFERRED_MODELS = {
    'ai_agent_tax_review': ['claude-opus-5-5', 'gpt-5', 'gpt-4.1'],
    'ai_agent_tax_statute': ['claude-opus-5-5', 'gpt-5', 'gpt-4.1'],
    'ai_agent_tax_filing': ['claude-sonnet-5-5', 'gpt-5-mini', 'gpt-4.1-mini'],
}


def post_init_hook(env):
    for xml_id, candidates in PREFERRED_MODELS.items():
        agent = env.ref(f'l10n_co_tax_assistant_ai.{xml_id}', raise_if_not_found=False)
        if not agent:
            continue
        available = {value for value, _label in agent._fields['llm_model']._description_selection(env)}
        model = next((candidate for candidate in candidates if candidate in available), None)
        if model:
            agent.llm_model = model
