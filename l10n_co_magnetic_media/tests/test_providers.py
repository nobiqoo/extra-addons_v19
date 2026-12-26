# -*- coding: utf-8 -*-
"""El asistente con los tres proveedores: OpenAI y Gemini (core de Odoo IA) y Claude (ai_anthropic).

Se simula la API HTTP de cada proveedor con su formato real de respuesta, así se prueba el armado de
la petición (esquema, archivos, historial, herramientas) y la lectura de la respuesta.
"""
import json
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from odoo.addons.ai.utils.llm_api_service import LLMApiService
from odoo.addons.ai_anthropic.utils import llm_api_service as anthropic_module

from ..models.mag_media_ai_config import schema_for_provider
from ..models.mag_media_ai_resolution import SPEC_SCHEMA
from ..models.mag_media_ai_account_proposal import ACCOUNTS_SCHEMA
from .test_mag_media_ai import RES_233

MODELS = {'openai': 'gpt-5', 'google': 'gemini-1.5-flash', 'anthropic': 'claude-sonnet-5-5'}


def _openai_text(text):
    return {'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': text}]}],
            'usage': {'input_tokens': 7, 'output_tokens': 3, 'input_tokens_details': {'cached_tokens': 0}}}


def _openai_tool(name, args):
    return {'output': [{'type': 'function_call', 'name': name, 'call_id': 'call_1', 'arguments': json.dumps(args)}]}


def _google_text(text):
    return {'candidates': [{'content': {'parts': [{'text': text}]}}],
            'usageMetadata': {'promptTokenCount': 7, 'candidatesTokenCount': 3}}


def _google_tool(name, args):
    return {'candidates': [{'content': {'parts': [{'functionCall': {'name': name, 'args': args}}]}}]}


def _anthropic_message(content, stop_reason):
    return {'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': 'claude-sonnet-5-5',
            'content': content, 'stop_reason': stop_reason, 'stop_sequence': None,
            'usage': {'input_tokens': 7, 'output_tokens': 3}}


def _anthropic_text(text):
    return _anthropic_message([{'type': 'text', 'text': text}], 'end_turn')


def _anthropic_tool(name, args):
    return _anthropic_message([{'type': 'tool_use', 'id': 'toolu_1', 'name': name, 'input': args}], 'tool_use')


ANSWERS = {'openai': (_openai_text, _openai_tool), 'google': (_google_text, _google_tool),
           'anthropic': (_anthropic_text, _anthropic_tool)}


def _strict_ok(schema, path='$'):
    """Reglas del modo estricto de OpenAI: objetos cerrados y todas las propiedades requeridas."""
    errors = []
    if schema.get('type') == 'object':
        if schema.get('additionalProperties') is not False:
            errors.append('%s sin additionalProperties: false' % path)
        if set(schema.get('required') or []) != set(schema.get('properties') or {}):
            errors.append('%s: required distinto de properties' % path)
        for key, sub in (schema.get('properties') or {}).items():
            errors += _strict_ok(sub, '%s.%s' % (path, key))
    if schema.get('type') == 'array':
        errors += _strict_ok(schema['items'], path + '[]')
    return errors


def _has_type_list(schema):
    if isinstance(schema, dict):
        return isinstance(schema.get('type'), list) or any(_has_type_list(v) for v in schema.values())
    if isinstance(schema, list):
        return any(_has_type_list(v) for v in schema)
    return False


@tagged('post_install', '-at_install', 'mag_media')
class TestMagMediaAiProviders(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env.user.write({'group_ids': [(4, env.ref('account.group_account_user').id)]})
        icp = env['ir.config_parameter'].sudo()
        icp.set_param('ai.openai_key', 'test-openai')
        icp.set_param('ai.google_key', 'test-google')
        icp.set_param('ai.anthropic_key', 'test-anthropic')
        cls.config = env['mag.media.ai.config']._get()
        cls.agent = cls.config.agent_id
        Account = env['account.account']
        cls.acc = Account.create({'code': '513526', 'name': 'Energía eléctrica prueba', 'account_type': 'expense'})
        bank = Account.create({'code': '111007', 'name': 'Banco proveedores', 'account_type': 'asset_cash'})
        journal = env['account.journal'].create({'name': 'Proveedores IA', 'code': 'PVIA', 'type': 'general'})
        env['account.move'].create({'move_type': 'entry', 'journal_id': journal.id, 'date': '2025-06-10', 'line_ids': [
            (0, 0, {'account_id': cls.acc.id, 'debit': 90000, 'name': 'x'}),
            (0, 0, {'account_id': bank.id, 'credit': 90000, 'name': 'x'})]}).action_post()
        if not env['mag.media'].search_count([('tax_year', '=', 2025)]):
            env['mag.media.year.wizard'].create({'target_year': 2025}).action_create()

    def _run(self, provider, answers):
        """Ejecuta con la API simulada del proveedor. Devuelve las peticiones enviadas."""
        self.agent.llm_model = MODELS[provider]
        bodies = []
        if provider == 'anthropic':
            import anthropic
            import httpx2

            def handler(request):
                bodies.append(json.loads(request.content))
                return httpx2.Response(200, json=answers.pop(0))

            def get_client(api_key):
                return anthropic.Anthropic(api_key=api_key, max_retries=0,
                                           http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))
            return bodies, patch.object(anthropic_module, '_get_client', get_client)

        def fake_request(service, method, endpoint, headers, body, **kwargs):
            self.assertEqual(service.provider, provider)
            bodies.append(body)
            return answers.pop(0)
        return bodies, patch.object(LLMApiService, '_request', autospec=True, side_effect=fake_request)

    def test_schemas_are_valid_for_every_provider(self):
        for schema in (SPEC_SCHEMA, ACCOUNTS_SCHEMA):
            self.assertEqual(_strict_ok(schema), [])
            google = schema_for_provider(schema, 'google')
            self.assertFalse(_has_type_list(google), 'Gemini recibe anyOf en lugar de type: [X, null]')
            self.assertEqual(schema_for_provider(schema, 'openai'), schema)
            self.assertEqual(schema_for_provider(schema, 'anthropic'), schema)

    def test_norm_analysis(self):
        for provider in ('openai', 'google', 'anthropic'):
            with self.subTest(provider=provider):
                resolution = self.env['mag.media.resolution'].create({
                    'name': 'Resolución %s' % provider, 'year_from': 2026,
                    'text': 'Artículo 4. Adiciónense los conceptos 5103, 5104 y 5105.'})
                text_answer = ANSWERS[provider][0]
                bodies, mock = self._run(provider, [text_answer(json.dumps(RES_233))])
                with mock:
                    resolution.action_ai_analyze()
                body = json.dumps(bodies[0], ensure_ascii=False)
                self.assertIn('Adiciónense los conceptos 5103', body, 'El texto va plano, no en base64')
                if provider == 'openai':
                    self.assertEqual(bodies[0]['text']['format']['type'], 'json_schema')
                elif provider == 'anthropic':
                    self.assertEqual(bodies[0]['output_config']['format']['type'], 'json_schema')
                else:
                    self.assertFalse(_has_type_list(bodies[0]['generationConfig']['responseJsonSchema']))
                self.assertTrue(resolution.change_ids.filtered(lambda c: c.target == '5103'))
                run = resolution.ai_run_ids
                self.assertEqual(run.state, 'done')
                self.assertIn(provider, run.llm_model)
                self.assertEqual((run.input_tokens, run.output_tokens), (7, 3))

    def test_account_proposals(self):
        answer = {'proposals': [{'account_code': '513526', 'kind': 'map', 'format_code': '1001',
                                 'concept_code': '5016', 'column_key': 'M', 'confidence': 'medium',
                                 'justification': 'Servicio público'}]}
        for provider in ('openai', 'google', 'anthropic'):
            with self.subTest(provider=provider):
                self.env['mag.media.account.proposal'].search([('account_id', '=', self.acc.id)]).unlink()
                bodies, mock = self._run(provider, [ANSWERS[provider][0](json.dumps(answer))])
                with mock:
                    self.env['mag.media.propose.wizard'].create({'tax_year': 2025, 'use_ai': True}).action_propose()
                proposal = self.env['mag.media.account.proposal'].search([('account_id', '=', self.acc.id)])
                self.assertEqual(proposal.concept_col_id.line_id.code, '5016')
                self.assertEqual(proposal.source, 'ai')

    def test_chat_with_tool_call(self):
        """Chat real de Odoo IA: historial con el contexto vacío, una llamada a herramienta y la respuesta."""
        for provider in ('openai', 'google', 'anthropic'):
            with self.subTest(provider=provider):
                text_answer, tool_answer = ANSWERS[provider]
                # Gemini manda los números como decimales
                year = 2025.0 if provider == 'google' else 2025
                bodies, mock = self._run(provider, [
                    tool_answer('mm_ai_tool_threshold', {'format_code': '1008', 'year': year}),
                    text_answer('El tope del 1008 en 2025 es de $500.000.'),
                ])
                channel = self.agent._get_or_create_ai_chat()
                message = channel.message_post(body='¿Cuál es el tope del 1008?', message_type='comment',
                                               author_id=self.env.user.partner_id.id)
                with mock:
                    self.agent._generate_response_for_channel(message, channel)
                self.assertEqual(len(bodies), 2, 'Se ejecutó la herramienta y se volvió a llamar al modelo')
                first = json.dumps(bodies[0], ensure_ascii=False)
                self.assertNotIn('"text": ""', first, 'Sin partes de texto vacías')
                self.assertNotIn('"text": "   "', first)
                self.assertNotIn('"content": ""', first)
                second = json.dumps(bodies[1], ensure_ascii=False)
                self.assertIn('500000', second, 'El resultado de la herramienta vuelve al modelo')
                self.assertNotIn('incorrect', second, 'El año decimal de Gemini se acepta')
                self.assertIn('500.000', channel.message_ids[0].body)
