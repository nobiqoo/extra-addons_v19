# -*- coding: utf-8 -*-
"""
Token usage of OpenAI and Gemini in the runs of the agent.

ai_anthropic adds the usage of Claude to the ``ai_usage_collector`` of the context; the
standard requests to OpenAI and Gemini only return it to the caller, and the agent is run
through ``ai.agent``, which drops it. Their helpers are wrapped here, once, and only add to
the collector inside a run of this agent (``dian_ai_run_id`` in the context), so other
modules that collect the usage on their own are not counted twice.
"""
from odoo.addons.ai.utils.llm_api_service import LLMApiService


def _collect(service, usage, model):
    context = service.env.context
    collector = context.get('ai_usage_collector')
    if collector is None or not context.get('dian_ai_run_id') or not usage:
        return
    for key in ('input_tokens', 'cached_tokens', 'output_tokens'):
        collector[key] = collector.get(key, 0) + (usage.get(key) or 0)
    if model:
        collector['model'] = model


def _patch():
    if getattr(LLMApiService, '_dian_ai_usage_patched', False):
        return
    request_openai = LLMApiService._request_llm_openai_helper
    request_google = LLMApiService._request_llm_google_helper

    def _request_llm_openai_helper(self, body, *args, **kwargs):
        result = request_openai(self, body, *args, **kwargs)
        _collect(self, result[3], body.get('model'))
        return result

    def _request_llm_google_helper(self, body, llm_model, *args, **kwargs):
        result = request_google(self, body, llm_model, *args, **kwargs)
        _collect(self, result[3], llm_model)
        return result

    LLMApiService._request_llm_openai_helper = _request_llm_openai_helper
    LLMApiService._request_llm_google_helper = _request_llm_google_helper
    LLMApiService._dian_ai_usage_patched = True


_patch()
