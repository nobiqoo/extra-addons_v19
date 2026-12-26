# -*- coding: utf-8 -*-
from unittest.mock import patch

from odoo.tests import HttpCase, tagged

from ..models.ai_agent import VOICE_MARK

ANSWER = 'Las ventas de octubre fueron 1.204 millones de pesos.'


@tagged('post_install', '-at_install')
class TestVoice(HttpCase):

    def test_session_info(self):
        agent = self.env.ref('agente_financiero.ai_agent_agente_financiero')
        admin = self.env.ref('base.user_admin')
        admin.lang = 'en_US'
        info = self.env['ai.agent'].with_user(admin)._gf_voice_session_info()
        self.assertEqual(info['partner_ids'], agent.partner_id.ids)
        self.assertEqual(info['lang'], 'es-CO', "The agent answers in Spanish: dictation stays in Spanish")
        self.assertEqual(info['mark'], VOICE_MARK)
        user = self.env['res.users'].create({'name': 'Sin acceso', 'login': 'gf_voice_no_access'})
        self.assertFalse(self.env['ai.agent'].with_user(user)._gf_voice_session_info())

    def test_spoken_style_only_for_dictated_questions(self):
        agent = self.env.ref('agente_financiero.ai_agent_agente_financiero')
        seen = []

        def fake(self, prompt, chat_history=None, extra_system_context=""):
            seen.append(extra_system_context)
            return [ANSWER]

        # Replace the call to the provider: the method of the ai module, parent of the override of this module
        parent = next(cls for cls in type(agent).__mro__
                      if '_generate_response' in vars(cls) and cls.__module__.startswith('odoo.addons.ai.'))
        with patch.object(parent, '_generate_response', fake):
            agent._generate_response(f'<p>{VOICE_MARK} ¿Cómo vamos?</p>')
            agent._generate_response('<p>¿Cómo vamos?</p>')
        self.assertIn('se leerá en voz alta', seen[0])
        self.assertNotIn('se leerá en voz alta', seen[1])

    def test_voice_tour(self):
        agent = self.env.ref('agente_financiero.ai_agent_agente_financiero')
        prompts = []

        def fake(self, prompt, chat_history=None, extra_system_context=""):
            prompts.append(prompt)
            return [ANSWER]

        with patch.object(type(agent), '_generate_response', fake):
            self.start_tour('/odoo/action-agente_financiero.action_gf_dashboard',
                            'agente_financiero_voice_tour', login='admin')
        self.assertTrue(prompts and VOICE_MARK in prompts[0], prompts)
