# -*- coding: utf-8 -*-
"""
Call to any AI provider with an OpenAI compatible Chat Completions API.

Most providers speak this protocol (OpenAI, Azure OpenAI, DeepSeek, Mistral, Groq,
OpenRouter, xAI, Ollama, and Anthropic and Google through their compatibility
endpoints), so one connection covers the ones the AI app of Odoo does not.
Structured output is not equally supported: the JSON schema is asked first, then
plain JSON mode, then no format at all; the answer is always parsed and validated
by the caller.
"""
import json
import logging
import re

import requests

from odoo import _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

TIMEOUT = 120
# provider: (label, base URL, authentication)
PRESETS = {
    'openai': ('OpenAI (ChatGPT)', 'https://api.openai.com/v1', 'bearer'),
    'anthropic': ('Anthropic (Claude)', 'https://api.anthropic.com/v1', 'bearer'),
    'google': ('Google (Gemini)', 'https://generativelanguage.googleapis.com/v1beta/openai', 'bearer'),
    'azure': ('Azure OpenAI', '', 'api_key'),
    'deepseek': ('DeepSeek', 'https://api.deepseek.com/v1', 'bearer'),
    'mistral': ('Mistral', 'https://api.mistral.ai/v1', 'bearer'),
    'groq': ('Groq', 'https://api.groq.com/openai/v1', 'bearer'),
    'openrouter': ('OpenRouter', 'https://openrouter.ai/api/v1', 'bearer'),
    'xai': ('xAI (Grok)', 'https://api.x.ai/v1', 'bearer'),
    'ollama': ('Ollama (servidor propio)', 'http://localhost:11434/v1', 'none'),
    'compatible': ('Otro proveedor compatible con OpenAI', '', 'bearer'),
}
PROVIDER_SELECTION = [(key, value[0]) for key, value in PRESETS.items()]


def _content(files):
    """Message parts of the files: text as text, images as data URL, PDF as file."""
    parts = []
    for file in files or []:
        mimetype, value = file['mimetype'], file['value']
        if mimetype == 'text/plain':
            parts.append({'type': 'text', 'text': value})
        elif mimetype.startswith('image/'):
            parts.append({'type': 'image_url', 'image_url': {'url': f'data:{mimetype};base64,{value}'}})
        else:
            parts.append({'type': 'file', 'file': {'filename': 'rut.pdf', 'file_data': f'data:{mimetype};base64,{value}'}})
    return parts


def _formats(schema):
    if not schema:
        return [None]
    return [
        {'type': 'json_schema', 'json_schema': {'name': 'rut', 'schema': schema, 'strict': True}},
        {'type': 'json_object'},
        None,
    ]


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


def _text(message):
    content = message.get('content') or ''
    if isinstance(content, list):
        return ''.join(part.get('text', '') for part in content if isinstance(part, dict))
    return content


def request_json(provider, base_url, api_key, model, system_prompt, user_prompt, files=None, schema=None):
    """Ask the model and return (answer, usage). ``answer`` is the parsed JSON with ``schema``, else the text."""
    if not base_url or not model:
        raise UserError(_('Configure la URL y el modelo del proveedor de IA en Ajustes › Contactos › Terceros desde el RUT.'))
    auth = PRESETS.get(provider, PRESETS['compatible'])[2]
    headers = {'Content-Type': 'application/json'}
    if api_key and auth == 'bearer':
        headers['Authorization'] = f'Bearer {api_key}'
    elif api_key and auth == 'api_key':
        headers['api-key'] = api_key
    if provider == 'openrouter':
        headers['X-Title'] = 'Odoo - Terceros desde el RUT'
    body = {
        'model': model,
        'messages': [
            {'role': 'system', 'content': system_prompt or ''},
            {'role': 'user', 'content': [{'type': 'text', 'text': user_prompt}] + _content(files)},
        ],
        'temperature': 0,
    }
    url = base_url.rstrip('/') + '/chat/completions'
    response = None
    for response_format in _formats(schema):
        payload = dict(body, response_format=response_format) if response_format else body
        try:
            response = requests.post(url, json=payload, headers=headers, timeout=TIMEOUT)
        except requests.RequestException as error:
            raise UserError(_('No hubo conexión con el proveedor de IA (%(url)s): %(error)s', url=url, error=error)) from error
        # 400/422: the provider does not take this output format; try the next one
        if response.status_code not in (400, 422) or response_format is None:
            break
        _logger.info('Provider %s rejected response_format %s: %s', provider, response_format['type'], response.text[:300])
    if response.status_code >= 400:
        raise UserError(_('El proveedor de IA respondió con error %(code)s: %(error)s',
                          code=response.status_code, error=response.text[:500]))
    data = response.json()
    choices = data.get('choices') or []
    if not choices:
        raise UserError(_('El proveedor de IA no devolvió respuesta: %s', json.dumps(data)[:500]))
    text = _text(choices[0].get('message') or {})
    usage = data.get('usage') or {}
    tokens = (usage.get('prompt_tokens') or 0) + (usage.get('completion_tokens') or 0)
    return (parse_json(text) if schema else text), tokens
