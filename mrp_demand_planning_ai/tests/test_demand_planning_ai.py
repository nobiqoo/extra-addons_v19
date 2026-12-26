# -*- coding: utf-8 -*-
import json
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.mrp_demand_planning.tests.test_demand_planning import TestDemandPlanning


def fake_agent(proposal, tokens=1000):
    """Stand-in for the LLM: calls the proposal tool as the model would."""
    def get_direct_response(self, prompt, context_message='', enable_html_response=False):
        collector = self.env.context.get('ai_usage_collector')
        if collector is not None:
            collector.update({'input_tokens': tokens, 'output_tokens': tokens // 10, 'model': 'claude-test'})
        if self.env.context.get('dp_ai_peak_id'):
            assert 'EVIDENCIA' in context_message
            result = self.env['demand.planning.peak']._ai_tool_propose(**proposal)
            return [result]
        return ['<p>El método ganó por menor WAPE.</p>']
    return get_direct_response


@tagged('post_install', '-at_install')
class TestDemandPlanningAi(TestDemandPlanning):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company.write({'dp_ai_enabled': True, 'dp_ai_user_id': cls.env.user.id})
        cls.proposal = {
            'cause': 'single_order', 'treatment': 'exclude', 'proposed_qty': 120.0, 'confidence': 0.85,
            'explanation': 'Pedido único de un cliente sin compras previas.', 'impact': 'Baja el SS 30 %.',
            'evidence': 'S00001',
        }

    def _peak(self):
        self._run(self.product)
        item = self._item(self.product)
        return item.peak_ids.filtered(lambda p: p.kind == 'history')[:1]

    def test_investigate_and_accept(self):
        peak = self._peak()
        Agent = type(self.env['ai.agent'])
        with patch.object(Agent, 'get_direct_response', fake_agent(self.proposal)):
            peak.action_ai_investigate()
        self.assertEqual(peak.ai_state, 'done')
        self.assertEqual(peak.ai_cause, 'single_order')
        self.assertEqual(peak.proposed_qty, 120.0)
        self.assertEqual(peak.state, 'pending', 'The agent never decides')
        self.assertTrue(peak.activity_ids)
        call = self.env['demand.planning.ai.call'].search([('peak_id', '=', peak.id)])
        self.assertEqual(call.input_tokens, 1000)
        self.assertEqual(call.llm_model, 'claude-test')
        self.company.invalidate_recordset(['dp_ai_tokens_this_month'])
        self.assertEqual(self.company.dp_ai_tokens_this_month, 1100)

        peak.action_accept()
        self.assertTrue(peak.ai_agreed)
        self.assertEqual(peak.history_id.qty_clean, 120.0)
        self.company.invalidate_recordset(['dp_ai_acceptance_rate'])
        self.assertEqual(self.company.dp_ai_acceptance_rate, 100.0)

    def test_invalid_proposal_is_rejected(self):
        peak = self._peak()
        result = json.loads(peak.with_context(dp_ai_peak_id=peak.id)._ai_tool_propose(
            **dict(self.proposal, cause='aliens')))
        self.assertIn('error', result)
        self.assertFalse(peak.ai_state)
        with self.assertRaises(UserError):
            peak._ai_tool_propose(**self.proposal)

    def test_governance(self):
        peak = self._peak()
        Agent = type(self.env['ai.agent'])
        self.company.dp_ai_monthly_token_cap = 500
        with patch.object(Agent, 'get_direct_response', fake_agent(self.proposal)):
            peak.action_ai_investigate()
            # Over the cap after the first call
            self.company.invalidate_recordset(['dp_ai_tokens_this_month'])
            with self.assertRaises(UserError):
                peak.action_ai_investigate()
        self.company.dp_ai_enabled = False
        with self.assertRaises(UserError):
            peak.action_ai_investigate()

    def test_explain(self):
        self._run(self.product)
        item = self._item(self.product)
        Agent = type(self.env['ai.agent'])
        with patch.object(Agent, 'get_direct_response', fake_agent(self.proposal)):
            item.action_ai_explain()
        self.assertIn('menor WAPE', item.message_ids[0].body)
        context = item._ai_explain_context()
        self.assertIn(item.method_used, context)

    def test_evidence(self):
        peak = self._peak()
        evidence = peak._ai_evidence()
        self.assertEqual(evidence['pico']['producto'], self.product.display_name)
        self.assertTrue(evidence['pedidos_del_periodo'])
        self.assertTrue(evidence['historia_reciente'])
