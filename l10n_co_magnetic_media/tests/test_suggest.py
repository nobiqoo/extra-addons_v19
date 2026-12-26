# -*- coding: utf-8 -*-
import json
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

SERVICE = 'odoo.addons.l10n_co_magnetic_media.models.mag_media_ai_config.LLMApiService'


@tagged('post_install', '-at_install', 'mag_media')
class TestMagMediaAiSuggest(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env.user.write({'group_ids': [(4, env.ref('account.group_account_user').id)]})
        cls.config = env['mag.media.ai.config']._get()
        cls.config.write({'ciiu_codes': '1392', 'business_description': 'Fabricamos textiles para el hogar.'})
        Account = env['account.account']
        cls.acc_fees = Account.create({'code': '511099', 'name': 'Honorarios revisoría', 'account_type': 'expense'})
        cls.acc_misc = Account.create({'code': '519599', 'name': 'Gastos diversos varios', 'account_type': 'expense'})
        cls.acc_bank = Account.create({'code': '111099', 'name': 'Banco sugerencias', 'account_type': 'asset_cash'})
        purchase = env['account.journal'].create({'name': 'Compras sugerencias', 'code': 'CSUG', 'type': 'general'})
        purchase.type = 'purchase'
        cls.partner = env['res.partner'].create({'name': 'Revisores Secretos SAS', 'vat': '901222333'})
        lines = []
        for account, amount in ((cls.acc_fees, 3000000), (cls.acc_misc, 400000)):
            lines += [(0, 0, {'account_id': account.id, 'partner_id': cls.partner.id, 'debit': amount, 'name': 'x'}),
                      (0, 0, {'account_id': cls.acc_bank.id, 'credit': amount, 'name': 'x'})]
        general = env['account.journal'].create({'name': 'General sugerencias', 'code': 'GSUG', 'type': 'general'})
        env['account.move'].create({'move_type': 'entry', 'journal_id': general.id, 'date': '2025-03-03',
                                    'line_ids': lines}).action_post()
        env['mag.media.year.wizard'].create({'target_year': 2025}).action_create()
        cls.f1001 = env['mag.media']._get_year_format('1001', 2025)
        cls.c5004 = cls._concept('5004', 'M')
        cls.c5004.account_ids = [(4, cls.acc_misc.id)]  # relación equivocada a propósito

    @classmethod
    def _concept(cls, code, letter):
        return cls.f1001.line_ids.filtered(lambda l: l.code == code).concept_ids.filtered(
            lambda c: c.sequence == letter)

    def test_suggest_accounts_for_format(self):
        answer = {'proposals': [
            {'account_code': '511099', 'action': 'map', 'concept_code': '5002', 'column_key': 'M',
             'confidence': 'high', 'justification': 'Honorarios pagados a terceros, deducibles'},
            {'account_code': '519599', 'action': 'unmap', 'concept_code': '5004', 'column_key': 'M',
             'confidence': 'medium', 'justification': 'No son servicios'},
            {'account_code': '519599', 'action': 'map', 'concept_code': '5016', 'column_key': 'M',
             'confidence': 'low', 'justification': 'Gasto diverso'},
            {'account_code': '519599', 'action': 'map', 'concept_code': '9999', 'column_key': 'M',
             'confidence': 'high', 'justification': 'inventado'},
        ]}
        calls = []

        def request_llm(service, llm_model, system_prompts, user_prompts, **kwargs):
            calls.append({'system': system_prompts, 'user': user_prompts, **kwargs})
            return [json.dumps(answer)]

        wizard = self.env['mag.media.ai.suggest.wizard'].with_context(default_format_id=self.f1001.id).create({
            'format_id': self.f1001.id, 'account_prefixes': '5', 'extra_context': 'Este año no hubo importaciones.'})
        self.assertEqual(str(wizard.date_from), '2025-01-01')
        with patch(SERVICE + '.request_llm', autospec=True, side_effect=request_llm):
            wizard.action_suggest()
        prompt = calls[0]['user'][0]
        self.assertIn('Fabricamos textiles', prompt)
        self.assertIn('1392', prompt)
        self.assertIn('Este año no hubo importaciones', prompt)
        self.assertIn('000188', prompt, 'Lleva la norma que aplica al 1001 en 2025')
        self.assertIn('aquí: 5004/M', prompt, 'Lleva la relación actual')
        self.assertIn('diarios: general', prompt, 'Lleva el perfil de operaciones')
        self.assertNotIn('901222333', prompt)
        self.assertNotIn('Revisores Secretos', prompt)
        self.assertNotIn('111099', prompt.split('## Cuentas con movimiento')[1], 'Filtra por prefijo')
        self.assertTrue(calls[0]['schema'])

        proposals = self.env['mag.media.account.proposal'].search([('format_id', '=', self.f1001.id)])
        self.assertEqual(len(proposals), 3)
        self.assertEqual(proposals.ai_run_id.discarded_count, 1)
        unmap = proposals.filtered(lambda p: p.kind == 'unmap')
        self.assertEqual(unmap.concept_col_id, self.c5004)
        with self.assertRaises(UserError):
            proposals.action_approve()  # hay una de confianza baja
        (proposals - proposals.filtered(lambda p: p.confidence == 'low')).action_approve()
        self.assertNotIn(self.acc_misc, self.c5004.account_ids, 'Se quitó la cuenta mal relacionada')
        self.assertIn(self.acc_fees, self._concept('5002', 'M').account_ids)
        unmap.action_reset()
        self.assertIn(self.acc_misc, self.c5004.account_ids, 'Volver a proponer restaura la relación')

        # Una segunda corrida no repite lo que ya está propuesto o aplicado
        with patch(SERVICE + '.request_llm', autospec=True, side_effect=request_llm):
            self.f1001._ai_suggest_accounts(wizard.date_from, wizard.date_to, prefixes='5')
        self.assertEqual(len(self.env['mag.media.account.proposal'].search([('format_id', '=', self.f1001.id)])), 3)

    def test_template_cannot_suggest(self):
        template = self.env.ref('l10n_co_magnetic_media.form_1001')
        with self.assertRaises(UserError):
            template.action_ai_suggest_accounts()
