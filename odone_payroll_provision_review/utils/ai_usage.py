# -*- coding: utf-8 -*-
"""
Token usage of a request to the LLM, for every provider of the AI app.

The standard service keeps the usage of a request in a logging session that only
lives while ``request_llm`` runs. The context manager is wrapped once, when this
module is imported, to copy that session into the collector opened by
``collect_usage()``. Without an open collector the wrapper only delegates, so it has
no effect on other callers nor on databases where this module is not installed.
"""
import threading
from contextlib import contextmanager

from odoo.addons.ai.utils import ai_logging, llm_api_service

_usage = threading.local()


@contextmanager
def collect_usage():
    """Collect the tokens of every LLM request made inside the block."""
    previous = getattr(_usage, 'collector', None)
    collector = {'input_tokens': 0, 'cached_tokens': 0, 'output_tokens': 0, 'api_calls': 0, 'tool_calls': 0}
    _usage.collector = collector
    try:
        yield collector
    finally:
        _usage.collector = previous


_original_response_logging = llm_api_service.ai_response_logging


@contextmanager
def _ai_response_logging(llm_model):
    with _original_response_logging(llm_model):
        session = ai_logging.get_ai_logging_session()
        try:
            yield
        finally:
            collector = getattr(_usage, 'collector', None)
            if collector is not None and session:
                collector['input_tokens'] += session.get('real_input_tokens') or 0
                collector['cached_tokens'] += session.get('cached_tokens') or 0
                collector['output_tokens'] += session.get('output_tokens') or 0
                collector['api_calls'] += session.get('api_calls') or 0
                collector['tool_calls'] += session.get('tool_calls') or 0
                collector['model'] = session.get('llm_model')


if not getattr(llm_api_service.ai_response_logging, '_provision_usage', False):
    _ai_response_logging._provision_usage = True
    llm_api_service.ai_response_logging = _ai_response_logging
