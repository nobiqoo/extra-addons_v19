# -*- coding: utf-8 -*-
import json
import re
from datetime import date
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.ai.utils.ai_logging import get_ai_logging_session
from odoo.addons.ai.utils.llm_api_service import LLMApiService

from .test_tax_return import TaxReturnCommon


@tagged('post_install', '-at_install')
class TestTaxReview(TaxReturnCommon):
    """Review of the concepts with the AI mocked: each test scripts what the agent answers."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for param in ('ai.openai_key', 'ai.google_key', 'ai.anthropic_key'):
            cls.env['ir.config_parameter'].sudo().set_param(param, 'test-key')
        cls.config.write({'token_limit_return': 0, 'token_limit_month': 0, 'confidence_threshold': 0.8})
        cls.tax_wh_purchases = cls.env['account.tax'].create({
            'name': 'RETENCION X COMPRAS 2.5%', 'amount': -2.5, 'type_tax_use': 'purchase',
            'l10n_co_tax_concept_id': cls.env.ref('l10n_co_tax_assistant_ai.concept_wh_purchases').id,
            'invoice_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                             Command.create({'repartition_type': 'tax', 'account_id': cls.acc_wh.id})],
            'refund_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                            Command.create({'repartition_type': 'tax', 'account_id': cls.acc_wh.id})]})

    def setUp(self):
        super().setUp()
        self.calls = []
        self.answers = []

    def _agent(self, tokens=(1000, 200)):
        """Mock of the provider: pops the scripted answer, a function of the line ids in the prompt."""
        test = self

        def request(service, llm_model, system_prompts, user_prompts, **kwargs):  # noqa: ARG001
            ids = [int(x) for x in re.findall(r'"line_id": (\d+)', user_prompts[0])]
            test.calls.append(ids)
            session = get_ai_logging_session()
            session['real_input_tokens'] += tokens[0]
            session['output_tokens'] += tokens[1]
            answer = test.answers.pop(0) if test.answers else (lambda ids: [])
            return [json.dumps({'observations': answer(ids), 'reviewed_line_ids': ids})]
        return patch.object(LLMApiService, '_request_llm_silent', request)

    def _maintenance_bill(self, day=date(2026, 3, 10)):
        return self._move('in_invoice', self.vendor_company, [(
            'Mantenimiento preventivo montacargas', 1000000, self.acc_expense, self.tax_wh_purchases)], day=day)

    @staticmethod
    def _wrong_concept(line_id_filter=None, confidence=0.95):
        def answer(ids):
            return [{'line_id': line_id, 'issue_type': 'wrong_concept', 'concept_caused': 'wh_purchases',
                     'concept_suggested': 'wh_services', 'severity': 'critical', 'confidence': confidence,
                     'explanation': 'Mantenimiento es un servicio, no una compra (art. 392 E.T.).',
                     'suggested_action': 'supplier_note'} for line_id in ids if not line_id_filter or line_id in line_id_filter]
        return answer

    def _observations(self, tax_return, **filters):
        return tax_return.observation_ids.filtered(lambda o: all(o[key] == value for key, value in filters.items()))

    # ── Caso 2: concepto mal causado ──────────────────────────────────────

    def test_wrong_concept_blocks_approval(self):
        self._maintenance_bill()
        f350 = self._return('f350')
        self.answers = [self._wrong_concept()]
        with self._agent():
            f350.action_generate_with_agent()
        observation = self._observations(f350, origin='ai')
        self.assertEqual(len(observation), 1)
        self.assertEqual((observation.severity, observation.concept_suggested_id.code), ('critical', 'wh_services'))
        self.assertEqual(observation.difference, 15000, '4 % de servicios menos 2,5 % de compras sobre 1.000.000')
        self.assertEqual(self._value(f350, '49'), 25000, 'El borrador se calcula con lo contabilizado')
        corrected = {line.code: line.amount_corrected for line in f350.line_ids}
        self.assertEqual((corrected['49'], corrected['44'], corrected['130']), (0, 40000, 40000))
        self.assertEqual(f350.ai_review_state, 'done')
        self.assertTrue(f350.ai_run_count)
        f350.action_submit_review()
        with self.assertRaisesRegex(UserError, 'crítica'):
            f350.with_user(self.approver).action_approve()

    # ── Casos 4 y 5: aprendizaje ──────────────────────────────────────────

    def test_accept_learns_rule_without_tokens(self):
        self._maintenance_bill()
        f350 = self._return('f350')
        self.answers = [self._wrong_concept()]
        with self._agent():
            f350.action_generate_with_agent()
        observation = self._observations(f350, origin='ai')
        self.env['l10n_co.tax.observation.decision.wizard'].create({
            'observation_ids': observation.ids, 'decision': 'accepted', 'reason': 'Se pide nota al proveedor'}).action_confirm()
        self.assertEqual(observation.state, 'accepted')
        self.assertEqual((observation.rule_id.state, observation.rule_id.concept_to_id.code), ('learned', 'wh_services'))
        # La siguiente factura igual: la regla la resuelve sin llamar a la IA
        second = self._maintenance_bill(day=date(2026, 3, 20))
        calls_before = len(self.calls)
        with self._agent():
            f350.action_generate_with_agent()
        self.assertEqual(len(self.calls), calls_before, 'Ninguna línea fue a la IA')
        from_rule = self._observations(f350, origin='rule').filtered(lambda o: o.move_id == second)
        self.assertEqual(from_rule.concept_suggested_id.code, 'wh_services')
        self.assertEqual(f350.ai_lines_sent, 0)

    def test_discard_with_reason(self):
        self._maintenance_bill()
        f350 = self._return('f350')
        self.answers = [self._wrong_concept()]
        with self._agent():
            f350.action_generate_with_agent()
        observation = self._observations(f350, origin='ai')
        wizard = self.env['l10n_co.tax.observation.decision.wizard'].create({
            'observation_ids': observation.ids, 'decision': 'discarded'})
        with self.assertRaisesRegex(UserError, 'motivo'):
            wizard.action_confirm()
        wizard.reason = 'Es compra de repuestos con instalación incluida'
        wizard.action_confirm()
        self.assertEqual((observation.state, observation.rule_id.state), ('discarded', 'rejected'))
        self.assertEqual(observation.decided_by, self.env.user)
        f350.action_submit_review()
        f350.with_user(self.approver).action_approve()
        self.assertEqual(f350.state, 'approved')

    # ── Caso 6: retención omitida ─────────────────────────────────────────

    def test_missing_withholding(self):
        bill = self._move('in_invoice', self.vendor_company, [('Servicio de aseo', 2000000, self.acc_expense, self.env['account.tax'])])
        f350 = self._return('f350')
        line = bill.invoice_line_ids

        def answer(ids):
            return [{'line_id': line.id, 'issue_type': 'missing_withholding', 'concept_caused': '',
                     'concept_suggested': 'wh_services', 'severity': 'critical', 'confidence': 0.9,
                     'explanation': 'Servicio por encima de la base mínima sin retención.', 'suggested_action': 'next_period'}]
        self.answers = [answer]
        with self._agent():
            f350.action_generate_with_agent()
        observation = self._observations(f350, issue_type='missing_withholding')
        self.assertEqual(observation.difference, 80000, '4 % de 2.000.000')
        self.assertEqual(f350.line_ids.filtered(lambda l: l.code == '44').amount_corrected, 80000)

    # ── Caso 7: IVA descontable improcedente ──────────────────────────────

    def test_undue_vat_deductible(self):
        bill = self._move('in_invoice', self.vendor_company, [('Atención a clientes - licores', 1000000, self.acc_expense, self.tax_vat_ded)])
        f300 = self._return('f300', 'bimonthly', 2)

        def answer(ids):
            return [{'line_id': bill.invoice_line_ids.id, 'issue_type': 'undue_vat_deductible', 'concept_caused': 'vat_goods_19',
                     'concept_suggested': '', 'severity': 'critical', 'confidence': 0.85,
                     'explanation': 'Gasto no deducible: el IVA no es descontable (art. 488 E.T.).', 'suggested_action': 'fix_before_filing'}]
        self.answers = [answer]
        with self._agent():
            f300.action_generate_with_agent()
        observation = self._observations(f300, issue_type='undue_vat_deductible')
        self.assertEqual(observation.difference, -190000)
        self.assertEqual(f300.line_ids.filtered(lambda l: l.code == '72').amount_corrected, 0)

    # ── Caso 14: límite de tokens ─────────────────────────────────────────

    def test_token_limit_partial_review(self):
        for day in range(1, 30):
            self._move('in_invoice', self.vendor_company, [('Servicio %s' % day, 500000, self.acc_expense, self.tax_wh_services)],
                       day=date(2026, 3, day))
        self.config.token_limit_return = 1000
        f350 = self._return('f350')
        with self._agent(tokens=(900, 200)):
            f350.action_generate_with_agent()
        self.assertEqual(len(self.calls), 1, 'Después del primer lote se alcanza el límite')
        self.assertEqual(f350.ai_review_state, 'partial')
        self.assertIn('límite de tokens', f350.ai_review_note)
        self.assertEqual(self._value(f350, '44'), 580000, 'La declaración se calcula completa')

    # ── Controles sin IA ──────────────────────────────────────────────────

    def test_deterministic_checks(self):
        self_withholder = self.env['res.partner'].create({
            'name': 'Gran Autorretenedor SA', 'is_company': True,
            'dian_obligation_type_ids': [Command.set(self.env['dian.type_code'].search([('dian_code', '=', 'O-15')]).ids)]})
        self._move('in_invoice', self_withholder, [('Servicio', 1000000, self.acc_expense, self.tax_wh_services)])
        wrong_rate = self.env['account.tax'].create({
            'name': 'RETENCION SERVICIOS 3%', 'amount': -3, 'type_tax_use': 'purchase',
            'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_wh_services').id,
            'invoice_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                             Command.create({'repartition_type': 'tax', 'account_id': self.acc_wh.id})],
            'refund_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                            Command.create({'repartition_type': 'tax', 'account_id': self.acc_wh.id})]})
        self._move('in_invoice', self.vendor_company, [('Servicio técnico', 1000000, self.acc_expense, wrong_rate)])
        self._move('in_invoice', self.vendor_company, [('Servicio pequeño', 50000, self.acc_expense, self.tax_wh_services)])
        f350 = self._return('f350')
        undue = self._observations(f350, issue_type='undue_withholding')
        self.assertEqual((undue.severity, undue.difference), ('critical', -40000))
        rate = self._observations(f350, issue_type='wrong_rate')
        self.assertEqual((rate.severity, rate.difference), ('critical', 10000))
        minimum = self._observations(f350, issue_type='below_minimum_base')
        self.assertEqual(minimum.severity, 'warning', 'Base de 50.000 por debajo de 2 UVT')

    def test_sale_without_tax_and_low_confidence(self):
        """Caso 16: sale without tax (control) and an excluded product at 19 %% (AI, low confidence)."""
        no_tax = self._move('out_invoice', self.customer, [('Venta sin impuesto', 500000, self.acc_income, self.env['account.tax'])])
        excluded = self._move('out_invoice', self.customer, [('Arroz', 300000, self.acc_income, self.tax_vat_gen)])
        f300 = self._return('f300', 'bimonthly', 2)

        def answer(ids):
            return [{'line_id': excluded.invoice_line_ids.id, 'issue_type': 'wrong_vat_rate', 'concept_caused': 'vat_generated_19',
                     'concept_suggested': 'vat_excluded', 'severity': 'critical', 'confidence': 0.6,
                     'explanation': 'El arroz está excluido de IVA (art. 424 E.T.).', 'suggested_action': 'fix_before_filing'}]
        self.answers = [answer]
        with self._agent():
            f300.action_generate_with_agent()
        missing = self._observations(f300, issue_type='missing_tax')
        self.assertEqual((missing.severity, missing.move_id), ('critical', no_tax))
        low = self._observations(f300, issue_type='wrong_vat_rate')
        self.assertEqual(low.severity, 'warning', 'Por debajo del umbral de confianza queda como advertencia')
        self.assertTrue(low.low_confidence)
        self.assertEqual(low.difference, -57000, 'El IVA generado baja')
        self.assertEqual(no_tax.l10n_co_tax_observation_count, 1)

    def test_unchanged_lines_not_resent(self):
        self._move('in_invoice', self.vendor_company, [('Servicio', 1000000, self.acc_expense, self.tax_wh_services)])
        f350 = self._return('f350')
        with self._agent():
            f350.action_generate_with_agent()
            first = len(self.calls)
            f350.action_generate_with_agent()
        self.assertEqual(first, 1)
        self.assertEqual(len(self.calls), 1, 'La línea revisada sin cambios no se reenvía')
