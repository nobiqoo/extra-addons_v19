"""Small protocol adapters. The tool executor and plan validator stay in Odoo."""
import json
import logging
import re
import secrets
from urllib.parse import quote

import requests

from odoo import _
from odoo.exceptions import UserError


_logger = logging.getLogger(__name__)
FINAL_TOOL = 'submit_dashboard_plan'
CONNECT_TIMEOUT = 5
MAX_RESPONSE_BYTES = 4 * 1024 * 1024


def _parts(content):
    return [{'type': 'input_text', 'text': content}] if isinstance(content, str) else content or []


def _binary(part):
    uri = part.get('image_url') or part.get('file_data') or ''
    header, data = uri.split(',', 1)
    return header.split(';', 1)[0].removeprefix('data:'), data


def _tool_calls(inputs):
    return {item['call_id']: item for item in inputs if item.get('type') == 'function_call'}


def _append_message(messages, role, content):
    if messages and messages[-1]['role'] == role:
        messages[-1]['content'].extend(content)
    else:
        messages.append({'role': role, 'content': content})


def chat_messages(inputs):
    messages = []
    for item in inputs:
        kind = item.get('type')
        if kind == 'bi_provider_turn':
            messages.append(item['message'])
        elif kind == 'function_call_output':
            messages.append({'role': 'tool', 'tool_call_id': item['call_id'], 'content': item['output']})
        elif kind == 'function_call':
            continue  # The original assistant tool_calls are in bi_provider_turn.
        elif item.get('role'):
            content = []
            for part in _parts(item.get('content')):
                if part['type'] in {'input_text', 'output_text', 'text'}:
                    content.append({'type': 'text', 'text': part['text']})
                elif part['type'] == 'input_image':
                    content.append({'type': 'image_url', 'image_url': {'url': part['image_url']}})
                elif part['type'] == 'input_file':
                    raise UserError(_('Esta conexión no admite PDF nativo. Seleccione otro modelo o adjunte capturas.'))
            role = 'system' if item['role'] == 'developer' else item['role']
            value = content[0]['text'] if len(content) == 1 and content[0]['type'] == 'text' else content
            messages.append({'role': role, 'content': value})
    return messages


def anthropic_messages(inputs):
    messages, system = [], []
    for item in inputs:
        kind = item.get('type')
        if kind == 'bi_provider_turn':
            messages.append(item['message'])  # Includes thinking/signatures exactly as received.
        elif kind == 'function_call':
            continue
        elif kind == 'function_call_output':
            _append_message(messages, 'user', [{'type': 'tool_result', 'tool_use_id': item['call_id'], 'content': item['output']}])
        elif item.get('role') == 'developer':
            system.extend(part['text'] for part in _parts(item['content']) if 'text' in part)
        elif item.get('role'):
            content = []
            for part in _parts(item.get('content')):
                if part['type'] in {'input_text', 'output_text', 'text'}:
                    content.append({'type': 'text', 'text': part['text']})
                elif part['type'] in {'input_image', 'input_file'}:
                    mimetype, data = _binary(part)
                    content.append({'type': 'document' if part['type'] == 'input_file' else 'image',
                                    'source': {'type': 'base64', 'media_type': mimetype, 'data': data}})
            _append_message(messages, item['role'], content)
    return '\n\n'.join(system), messages


def gemini_messages(inputs):
    contents, system = [], []
    calls = _tool_calls(inputs)
    for item in inputs:
        kind = item.get('type')
        if kind == 'bi_provider_turn':
            contents.append(item['message'])  # Preserve thoughtSignature on function-call parts.
        elif kind == 'function_call':
            continue
        elif kind == 'function_call_output':
            call = calls[item['call_id']]
            result = {'name': call['name'], 'response': json.loads(item['output'])}
            if call.get('native_id'):
                result['id'] = call['native_id']
            if contents and contents[-1]['role'] == 'user':
                contents[-1]['parts'].append({'functionResponse': result})
            else:
                contents.append({'role': 'user', 'parts': [{'functionResponse': result}]})
        elif item.get('role') == 'developer':
            system.extend({'text': part['text']} for part in _parts(item['content']) if 'text' in part)
        elif item.get('role'):
            parts = []
            for part in _parts(item.get('content')):
                if part['type'] in {'input_text', 'output_text', 'text'}:
                    parts.append({'text': part['text']})
                elif part['type'] in {'input_image', 'input_file'}:
                    mimetype, data = _binary(part)
                    parts.append({'inlineData': {'mimeType': mimetype, 'data': data}})
            role = 'model' if item['role'] == 'assistant' else 'user'
            if contents and contents[-1]['role'] == role:
                contents[-1]['parts'].extend(parts)
            else:
                contents.append({'role': role, 'parts': parts})
    return {'parts': system}, contents


class DashboardTransport:
    def __init__(self, env, provider, model):
        self.env, self.provider, self.model = env, provider.sudo(), model.sudo() if model else None

    def _headers(self):
        provider = self.provider
        token = provider._api_token()
        if provider.auth_type != 'none' and not token:
            raise UserError(_('Configure la clave API de %s antes de usar esta conexión.', provider.name))
        headers = {'Content-Type': 'application/json'}
        if provider.auth_type == 'bearer':
            headers['Authorization'] = 'Bearer ' + token
        elif provider.auth_type in {'api_key', 'anthropic', 'google'}:
            headers[{'api_key': 'api-key', 'anthropic': 'x-api-key', 'google': 'x-goog-api-key'}[provider.auth_type]] = token
        if provider.protocol == 'anthropic':
            headers['anthropic-version'] = provider.api_version or '2023-06-01'
        return headers

    def _send(self, endpoint, body=None, method='POST', *, read_timeout=None):
        if not self.provider.base_url:
            raise UserError(_('Configure la URL base de %s.', self.provider.name))
        url = self.provider.base_url.rstrip('/') + '/' + endpoint.lstrip('/')
        try:
            with requests.request(method, url, headers=self._headers(), json=body, timeout=(CONNECT_TIMEOUT, read_timeout),
                                  allow_redirects=False, stream=True) as response:
                raw = bytearray()
                for chunk in response.iter_content(65536):
                    raw.extend(chunk)
                    if len(raw) > MAX_RESPONSE_BYTES:
                        raise UserError(_('La respuesta del proveedor es demasiado grande. Reduzca la solicitud.'))
                try:
                    result = json.loads(raw)
                except (ValueError, UnicodeDecodeError):
                    result = {}
                if not 200 <= response.status_code < 300:
                    # Do not echo URLs, credentials, prompts or arbitrary proxy error bodies.
                    _logger.warning('BI AI provider %s returned HTTP %s', self.provider.id, response.status_code)
                    message = {401: _('Clave API incorrecta o vencida.'), 403: _('La cuenta no tiene acceso al modelo.'),
                               404: _('Revise la URL base y el identificador del modelo.'),
                               429: _('El proveedor alcanzó su cuota o límite de solicitudes.'),
                               400: _('La API rechazó el modelo o el formato de la solicitud. Revise su configuración.')}.get(
                                   response.status_code, _('El proveedor no pudo completar la solicitud.'))
                    raise UserError(_('%s: %s (HTTP %s)', self.provider.name, message, response.status_code))
                if not isinstance(result, dict) or not result:
                    raise UserError(_('El proveedor no devolvió una respuesta JSON válida.'))
                return result
        except requests.exceptions.Timeout as error:
            raise UserError(_('Se agotó el tiempo de espera de %s. Intente una solicitud más corta.', self.provider.name)) from error
        except requests.exceptions.RequestException as error:
            raise UserError(_('No se pudo conectar con %s. Revise la conexión del servidor.', self.provider.name)) from error

    def complete(self, inputs, tools, schema, final=False):
        provider = self.provider
        if provider.protocol == 'responses':
            body = {'model': self.model.code, 'input': inputs, 'store': False,
                'max_output_tokens': provider.max_tokens, 'tools': tools, 'tool_choice': 'none' if final else 'auto',
                'parallel_tool_calls': False,
                'text': {'format': {'type': 'json_schema', 'name': 'bi_dashboard_plan', 'schema': schema, 'strict': True}}}
            if provider.provider in {'openai', 'azure', 'xai'}:
                body['include'] = ['reasoning.encrypted_content']
            return self._send('responses', body)
        submit = {'name': FINAL_TOOL, 'description': 'Entrega la explicación o propuesta completa para revisión del usuario. No guarda cambios.', 'parameters': schema}
        definitions = [submit] if final else [*tools, submit]
        instruction = '\nEntrega siempre la respuesta final mediante submit_dashboard_plan. No ejecutes otras herramientas en ese mismo turno.'
        inputs = [{'role': 'developer', 'content': instruction}, *inputs]
        try:
            if provider.protocol == 'chat':
                body = {'model': self.model.code, 'messages': chat_messages(inputs), 'max_tokens': provider.max_tokens,
                        'tools': [{'type': 'function', 'function': {key: tool[key] for key in ('name', 'description', 'parameters')}} for tool in definitions],
                        'tool_choice': {'type': 'function', 'function': {'name': FINAL_TOOL}} if final else 'auto'}
                response = self._send('chat/completions', body)
                choice = response['choices'][0]
                if choice.get('finish_reason') == 'length':
                    return {'status': 'incomplete'}
                message = choice['message']
                native = {key: message[key] for key in ('role', 'content', 'tool_calls', 'reasoning_content', 'reasoning_details') if key in message}
                native.setdefault('role', 'assistant')
                actions = []
                for index, call in enumerate(native.get('tool_calls') or []):
                    call['id'] = call.get('id') or 'bi_' + secrets.token_hex(8)
                    actions.append({'type': 'function_call', 'call_id': call['id'], 'name': call['function']['name'],
                                    'arguments': call['function']['arguments']})
                return self._normalized(native, actions, message.get('content'), bool(message.get('refusal')))
            if provider.protocol == 'anthropic':
                system, messages = anthropic_messages(inputs)
                response = self._send('messages', {'model': self.model.code, 'max_tokens': provider.max_tokens,
                    'system': system, 'messages': messages,
                    'tools': [{'name': tool['name'], 'description': tool['description'], 'input_schema': tool['parameters']} for tool in definitions],
                    'tool_choice': {'type': 'auto'}})
                if response.get('stop_reason') == 'max_tokens':
                    return {'status': 'incomplete'}
                actions = [{'type': 'function_call', 'call_id': part['id'], 'name': part['name'], 'arguments': json.dumps(part['input'])}
                           for part in response['content'] if part['type'] == 'tool_use']
                text = ''.join(part['text'] for part in response['content'] if part['type'] == 'text')
                return self._normalized({'role': 'assistant', 'content': response['content']}, actions, text, response.get('stop_reason') == 'refusal')
            if provider.protocol == 'gemini':
                system, contents = gemini_messages(inputs)
                response = self._send('models/' + quote(self.model.code.removeprefix('models/'), safe='') + ':generateContent', {
                    'systemInstruction': system, 'contents': contents, 'generationConfig': {'maxOutputTokens': provider.max_tokens},
                    'tools': [{'functionDeclarations': [{'name': tool['name'], 'description': tool['description'],
                                                        'parametersJsonSchema': tool['parameters']} for tool in definitions]}],
                    'toolConfig': {'functionCallingConfig': {'mode': 'ANY', 'allowedFunctionNames': [FINAL_TOOL]}} if final else {'functionCallingConfig': {'mode': 'AUTO'}},
                })
                candidates = response.get('candidates') or []
                if not candidates:
                    return self._normalized({}, [], '', True)
                candidate = candidates[0]
                if candidate.get('finishReason') == 'MAX_TOKENS':
                    return {'status': 'incomplete'}
                native = candidate.get('content') or {'role': 'model', 'parts': []}
                actions = []
                for index, part in enumerate(native.get('parts') or []):
                    if 'functionCall' in part:
                        call = part['functionCall']
                        actions.append({'type': 'function_call', 'call_id': call.get('id') or 'bi_' + secrets.token_hex(8), 'native_id': call.get('id'),
                                        'name': call['name'], 'arguments': json.dumps(call.get('args') or {})})
                text = ''.join(part.get('text', '') for part in native.get('parts') or [] if not part.get('thought'))
                return self._normalized(native, actions, text, candidate.get('finishReason') in {'SAFETY', 'RECITATION', 'BLOCKLIST', 'PROHIBITED_CONTENT'})
        except (KeyError, TypeError, IndexError) as error:
            raise UserError(_('La respuesta de %s no coincide con el protocolo configurado.', provider.name)) from error
        raise UserError(_('El protocolo de la conexión no es compatible.'))

    @staticmethod
    def _normalized(native, actions, text='', refusal=False):
        if refusal:
            return {'status': 'completed', 'output': [{'type': 'message', 'content': [{'type': 'refusal'}]}]}
        output = [{'type': 'bi_provider_turn', 'message': native}, *actions] if actions else []
        if text:
            output.append({'type': 'message', 'content': [{'type': 'output_text', 'text': text}]})
        return {'status': 'completed', 'output': output}

    def list_models(self):
        result = self._send('models', method='GET', read_timeout=self.provider.timeout)
        raw = result.get('models') if self.provider.protocol == 'gemini' else result.get('data')
        if not isinstance(raw, list):
            raise UserError(_('Esta API no ofrece un catálogo compatible. Agregue el identificador del modelo manualmente.'))
        items, seen = [], set()
        for item in raw:
            if not isinstance(item, dict):
                continue
            if self.provider.protocol == 'gemini' and 'generateContent' not in item.get('supportedGenerationMethods', []):
                continue
            code = item.get('id') or item.get('name', '').removeprefix('models/')
            if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/@+\-]{0,199}', code) or code in seen:
                continue
            seen.add(code)
            items.append((code, str(item.get('display_name') or item.get('displayName') or code)[:160]))
            if len(items) >= 500:
                break
        return items
