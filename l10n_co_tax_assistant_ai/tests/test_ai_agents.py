# -*- coding: utf-8 -*-
import json
from unittest.mock import patch

import anthropic
import httpx2

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.ai.utils.ai_logging import get_ai_logging_session
from odoo.addons.ai.utils.llm_api_service import LLMApiService
from odoo.addons.ai_anthropic.utils import llm_api_service as anthropic_service
from odoo.addons.l10n_co_tax_assistant_ai.hooks import post_init_hook
from odoo.addons.l10n_co_tax_assistant_ai.models.l10n_co_tax_ai import TokenLimitReached


@tagged('post_install', '-at_install')
class TestTaxAssistantAgents(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.config = cls.env['l10n_co.tax.config'].create({'user_id': cls.env.user.id, 'token_limit_month': 0})
        cls.review_agent = cls.env.ref('l10n_co_tax_assistant_ai.ai_agent_tax_review')

    def setUp(self):
        super().setUp()
        self.calls = []
        params = self.env['ir.config_parameter'].sudo()
        for param in ('ai.openai_key', 'ai.google_key', 'ai.anthropic_key'):
            params.set_param(param, 'test-key')

    def _fake_llm(self, answer, tokens=(100, 20), error=None):
        test = self

        def request_llm(service, llm_model, system_prompts, user_prompts, **kwargs):  # noqa: ARG001
            test.calls.append({'provider': service.provider, 'model': llm_model, 'system': system_prompts,
                               'user': user_prompts, 'schema': kwargs.get('schema')})
            session = get_ai_logging_session()
            session['real_input_tokens'] += tokens[0]
            session['output_tokens'] += tokens[1]
            if error:
                raise UserError(error)
            return [answer]
        return patch.object(LLMApiService, '_request_llm_silent', request_llm)

    def test_provider_follows_agent_model(self):
        """The client picks the provider by picking the agent's model."""
        Run = self.env['l10n_co.tax.ai.run']
        for llm_model, provider in (('gpt-4.1', 'openai'), ('gemini-1.5-flash', 'google')):
            self.review_agent.llm_model = llm_model
            with self._fake_llm('OK'):
                self.assertEqual(self.config._ai_request('review', 'Hola'), 'OK')
            self.assertEqual(self.calls[-1]['provider'], provider)
            run = Run.search([('company_id', '=', self.env.company.id)], limit=1)
            self.assertEqual((run.provider, run.llm_model, run.state, run.total_tokens), (provider, llm_model, 'done', 120))

    def test_other_agent_per_role(self):
        other = self.env['ai.agent'].create({'name': 'Mi agente', 'llm_model': 'gemini-1.5-flash', 'system_prompt': 'X'})
        self.config.statute_agent_id = other
        with self._fake_llm('OK'):
            self.config._ai_request('statute', 'Hola')
        self.assertEqual(self.calls[-1]['provider'], 'google')
        self.assertEqual(self.calls[-1]['system'][0], 'X')
        self.assertIn('Google', self.config.statute_agent_model)

    def test_schema_and_knowledge_base(self):
        self.config.knowledge_base = '<p>Los fletes van como servicios.</p>'
        with self._fake_llm('{"observations": []}'):
            result = self.config._ai_request('review', 'Revise', schema={'type': 'object'})
        self.assertEqual(result, {'observations': []})
        self.assertTrue(any('fletes' in prompt for prompt in self.calls[-1]['system']))

    def test_error_is_logged(self):
        # The callers catch the error and go on, so the log stays (assertRaises would roll it back)
        with self._fake_llm('', error='No API key set for provider'):
            try:
                self.config._ai_request('review', 'Hola')
                self.fail('Debió fallar')
            except UserError:
                pass
        run = self.env['l10n_co.tax.ai.run'].search([], limit=1)
        self.assertEqual(run.state, 'error')
        self.assertIn('API key', run.error)

    def test_month_token_limit(self):
        self.config.token_limit_month = 100
        with self._fake_llm('OK', tokens=(90, 20)):
            self.config._ai_request('review', 'Hola')
            try:
                self.config._ai_request('review', 'Otra')
                self.fail('Debió detenerse por el límite')
            except TokenLimitReached:
                pass
        self.assertEqual(len(self.calls), 1, 'Pasado el límite no se llama al proveedor')
        self.assertEqual(self.env['l10n_co.tax.ai.run'].search([], limit=1).state, 'skipped')

    def test_test_agents_button(self):
        with self._fake_llm('OK'):
            action = self.config.action_test_agents()
        self.assertEqual(action['params']['type'], 'success')
        self.assertEqual(len(self.calls), 3)

    def test_hook_picks_installed_model(self):
        post_init_hook(self.env)
        available = {value for value, _label in self.review_agent._fields['llm_model']._description_selection(self.env)}
        self.assertIn('claude-opus-5-5', available, 'ai_anthropic es dependencia: Claude siempre está disponible')
        self.assertEqual(self.review_agent.llm_model, 'claude-opus-5-5')

    def test_provider_without_key_is_not_called(self):
        self.env['ir.config_parameter'].sudo().set_param('ai.google_key', False)
        self.review_agent.llm_model = 'gemini-1.5-flash'
        self.assertFalse(self.config.google_connected)
        self.assertTrue(self.config.anthropic_connected)
        with self._fake_llm('OK'), self.assertRaisesRegex(UserError, 'Google'):
            self.config._ai_request('review', 'Hola')
        self.assertFalse(self.calls)

    def test_claude_end_to_end(self):
        """Claude through the real ai_anthropic connector, with the Anthropic API mocked."""
        requests = []

        def handler(request):
            requests.append(json.loads(request.content))
            return httpx2.Response(200, json={
                'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': 'claude-sonnet-5-5',
                'content': [{'type': 'text', 'text': '{"ok": true}'}], 'stop_reason': 'end_turn',
                'stop_sequence': None, 'usage': {'input_tokens': 40, 'output_tokens': 7, 'cache_read_input_tokens': 0},
            })

        def get_client(api_key):
            return anthropic.Anthropic(api_key=api_key, max_retries=0,
                                       http_client=httpx2.Client(transport=httpx2.MockTransport(handler)))

        self.review_agent.llm_model = 'claude-sonnet-5-5'
        with patch.object(anthropic_service, '_get_client', get_client):
            result = self.config._ai_request('review', 'Revise', schema={'type': 'object', 'properties': {'ok': {'type': 'boolean'}}})
        self.assertEqual(result, {'ok': True})
        self.assertEqual(requests[0]['model'], 'claude-sonnet-5-5')
        run = self.env['l10n_co.tax.ai.run'].search([], limit=1)
        self.assertEqual((run.provider, run.input_tokens, run.output_tokens), ('anthropic', 40, 7))

    def test_openai_end_to_end(self):
        """OpenAI through the standard connector of Odoo, with the HTTP call mocked."""
        requests_sent = []

        def fake_request(service, method, endpoint, headers, body, **kwargs):  # noqa: ARG001
            requests_sent.append((endpoint, body))
            return {
                'output': [{'type': 'message', 'content': [{'type': 'output_text', 'text': '{"ok": true}'}]}],
                'usage': {'input_tokens': 30, 'output_tokens': 5, 'input_tokens_details': {'cached_tokens': 0}},
            }

        self.review_agent.llm_model = 'gpt-4.1'
        with patch.object(LLMApiService, '_request', fake_request):
            result = self.config._ai_request('review', 'Revise', schema={'type': 'object', 'properties': {'ok': {'type': 'boolean'}}})
        self.assertEqual(result, {'ok': True})
        self.assertEqual(requests_sent[0][0], '/responses')
        self.assertEqual(requests_sent[0][1]['model'], 'gpt-4.1')
        run = self.env['l10n_co.tax.ai.run'].search([], limit=1)
        self.assertEqual((run.provider, run.input_tokens, run.output_tokens), ('openai', 30, 5))

    def test_provider_keys_together_in_ai_settings(self):
        """The Claude key is with the ChatGPT and Gemini keys, in Settings › AI › Providers."""
        action = self.config.action_open_ai_settings()
        self.assertEqual(action['res_model'], 'res.config.settings')
        arch = self.env['res.config.settings'].get_views([(False, 'form')])['views']['form']['arch']
        block = arch[arch.index('name="ai_providers"'):]
        block = block[:block.index('</block>')]
        for setting in ('openai_provider', 'google_provider', 'anthropic_provider'):
            self.assertIn('id="%s"' % setting, block)
