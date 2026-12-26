# -*- coding: utf-8 -*-
import json
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

SERVICE = 'odoo.addons.l10n_co_magnetic_media.models.mag_media_ai_config.LLMApiService'

RES_233 = {
    'summary': '- 1001: conceptos 5103, 5104 y 5105\n- 1008: tope de 12 UVT',
    'applies_from_year': 2026,
    'modifies': 'Resolución 000162 de 2023',
    'formats': [
        {'code': '1001', 'name': 'Pagos o abonos en cuenta', 'version': None, 'article': 'Art. 4',
         'concepts_complete': False, 'columns_complete': False, 'threshold_amount': None, 'threshold_unit': None,
         'threshold_article': None, 'columns': [], 'rules': [], 'concepts': [
             {'code': c, 'name': 'Concepto %s' % c, 'replaces': None, 'action': 'keep', 'article': 'Art. 4',
              'quote': 'adiciónese el concepto %s' % c} for c in ('5103', '5104', '5105')]},
        {'code': '1003', 'name': 'Retenciones que le practicaron', 'version': None, 'article': 'Art. 5',
         'concepts_complete': False, 'columns_complete': False, 'threshold_amount': None, 'threshold_unit': None,
         'threshold_article': None, 'columns': [], 'rules': [], 'concepts': [
             {'code': '1309', 'name': 'Retención por IVA', 'replaces': None, 'action': 'keep',
              'article': 'Art. 5', 'quote': 'la base es el valor del IVA'}]},
        {'code': '1008', 'name': 'Cuentas por cobrar', 'version': None, 'article': 'Art. 9',
         'concepts_complete': False, 'columns_complete': False, 'threshold_amount': 12, 'threshold_unit': 'uvt',
         'threshold_article': 'Art. 9 par. 1', 'columns': [], 'rules': [], 'concepts': []},
        {'code': '1007', 'name': 'Ingresos recibidos', 'version': None, 'article': 'Art. 11',
         'concepts_complete': False, 'columns_complete': False, 'threshold_amount': None, 'threshold_unit': None,
         'threshold_article': None, 'columns': [], 'concepts': [], 'rules': [
             {'description': 'Las copropiedades no reportan cuotas de administración, intereses de mora ni multas',
              'article': 'Art. 11', 'quote': 'no deberán reportar'}]},
        {'code': '1647', 'name': 'Ingresos recibidos para terceros', 'version': '1', 'article': 'Art. 20',
         'concepts_complete': True, 'columns_complete': True, 'threshold_amount': None, 'threshold_unit': None,
         'threshold_article': None, 'rules': [], 'concepts': [
             {'code': '4001', 'name': 'Ingresos para terceros', 'replaces': None, 'action': 'keep',
              'article': 'Art. 20', 'quote': '...'}],
         'columns': [{'name': n, 'col_type': t, 'size': None, 'required': True, 'action': 'keep',
                      'article': 'Anexo 1647'} for n, t in (('Concepto', 'code'), ('Tipo de documento', 'doc_type'),
                                                            ('Número de identificación', 'id'),
                                                            ('Valor total de la operación', 'amount'))]},
    ],
}


@tagged('post_install', '-at_install', 'mag_media')
class TestMagMediaAi(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        env.user.write({'group_ids': [(4, env.ref('account.group_account_user').id)]})
        cls.config = env['mag.media.ai.config']._get()
        Account = env['account.account']
        cls.acc_mapped = Account.create({'code': '511025', 'name': 'Honorarios asesoría', 'account_type': 'expense'})
        cls.acc_new = Account.create({'code': '513525', 'name': 'Servicio de acueducto', 'account_type': 'expense'})
        cls.acc_dep = Account.create({'code': '516015', 'name': 'Depreciación equipo', 'account_type': 'expense'})
        cls.acc_bank = Account.create({'code': '111006', 'name': 'Banco IA', 'account_type': 'asset_cash'})
        journal = env['account.journal'].create({'name': 'IA', 'code': 'MMIA', 'type': 'general'})
        cls.partner = env['res.partner'].create({'name': 'Tercero Secreto SAS', 'vat': '901999888'})
        lines = []
        for account, amount in ((cls.acc_mapped, 500000), (cls.acc_new, 120000), (cls.acc_dep, 90000)):
            lines += [(0, 0, {'account_id': account.id, 'partner_id': cls.partner.id, 'debit': amount, 'name': 'x'}),
                      (0, 0, {'account_id': cls.acc_bank.id, 'credit': amount, 'name': 'x'})]
        env['account.move'].create({'move_type': 'entry', 'journal_id': journal.id, 'date': '2025-05-10',
                                    'line_ids': lines}).action_post()
        env['mag.media.year.wizard'].create({'target_year': 2025}).action_create()
        cls.f1001 = env['mag.media']._get_year_format('1001', 2025)
        cls.c5002 = cls.f1001.line_ids.filtered(lambda l: l.code == '5002').concept_ids.filtered(
            lambda c: c.sequence == 'M')
        cls.c5002.account_ids = [(4, cls.acc_mapped.id)]
        env['mag.media.lesson'].create({
            'name': 'Servicios públicos al 5016', 'kind': 'other', 'state': 'learned',
            'content': 'Los servicios públicos de la compañía se reportan en el 5016, columna M.'})

    def _mock(self, payloads, calls):
        def request_llm(service, llm_model, system_prompts, user_prompts, **kwargs):
            calls.append({'system': system_prompts, 'user': user_prompts, **kwargs})
            payload = payloads.pop(0)
            if isinstance(payload, Exception):
                raise payload
            return [json.dumps(payload)]
        return patch(SERVICE + '.request_llm', autospec=True, side_effect=request_llm)

    def test_norm_analysis_proposes_changes_without_applying(self):
        resolution = self.env['mag.media.resolution'].create({
            'name': 'Resolución 000233 de 2025', 'year_from': 2026,
            'text': 'Artículo 4. Adiciónense los conceptos 5103, 5104 y 5105 al formato 1001...'})
        calls = []
        with self._mock([RES_233], calls):
            resolution.action_ai_analyze()
        self.assertEqual(len(calls), 1)
        self.assertIn('5002', calls[0]['user'][0], 'El prompt lleva la configuración vigente')
        self.assertEqual(calls[0]['files'][0]['mimetype'], 'text/plain')
        self.assertTrue(calls[0]['schema'])
        changes = resolution.change_ids
        found = {(c.format_code, c.change_type, c.target) for c in changes}
        for expected in [('1001', 'concept_new', '5103'), ('1001', 'concept_new', '5104'),
                         ('1001', 'concept_new', '5105'), ('1003', 'concept_new', '1309'),
                         ('1008', 'threshold', '1008'), ('1647', 'format_new', '1647')]:
            self.assertIn(expected, found)
        self.assertTrue(changes.filtered(lambda c: c.format_code == '1007' and c.change_type == 'rule'))
        self.assertFalse(changes.filtered(lambda c: c.change_type == 'concept_removed'),
                         'Una modificación parcial no elimina conceptos')
        self.assertTrue(all(c.article for c in changes))
        self.assertTrue(all(c.state == 'proposed' for c in changes))
        self.assertFalse(self.env['mag.media']._get_year_format('1001', 2026), 'Nada se aplica sin aceptación')
        self.assertEqual(resolution.state, 'analyzed')
        self.assertEqual(resolution.ai_run_ids.state, 'done')
        self.assertEqual(resolution.ai_run_ids.result_count, 5)

    def test_norm_analysis_warns_year_mismatch(self):
        resolution = self.env['mag.media.resolution'].create({'name': 'R', 'year_from': 2025, 'text': 'texto'})
        with self._mock([RES_233], []):
            resolution.action_ai_analyze()
        self.assertIn('2026', resolution.summary)

    def test_norm_analysis_error(self):
        resolution = self.env['mag.media.resolution'].create({'name': 'R', 'year_from': 2026, 'text': 'texto'})
        with self._mock([UserError('sin cupo')], []), self.assertRaises(UserError):
            resolution.action_ai_analyze()

    def test_account_proposals_ai(self):
        calls = []
        answer = {'proposals': [
            {'account_code': '513525', 'kind': 'map', 'format_code': '1001', 'concept_code': '5016',
             'column_key': 'M', 'confidence': 'medium', 'justification': 'Servicio público, gasto deducible'},
            {'account_code': '513525', 'kind': 'map', 'format_code': '1001', 'concept_code': '9999',
             'column_key': 'M', 'confidence': 'high', 'justification': 'inventado'},
            {'account_code': '516015', 'kind': 'exclude', 'format_code': None, 'concept_code': None,
             'column_key': None, 'confidence': 'high', 'justification': 'La depreciación no es un pago a terceros'},
            {'account_code': '111006', 'kind': 'map', 'format_code': '1001', 'concept_code': '5004',
             'column_key': 'M', 'confidence': 'low', 'justification': 'Dudoso'},
        ]}
        wizard = self.env['mag.media.propose.wizard'].create({'tax_year': 2025, 'use_ai': True})
        with self._mock([answer], calls):
            wizard.action_propose()
        prompt = calls[0]['user'][0]
        self.assertIn('513525', prompt)
        self.assertNotIn('511025', prompt.split('## Cuentas a relacionar')[1], 'Las relacionadas no se envían')
        self.assertNotIn('901999888', prompt)
        self.assertNotIn('Tercero Secreto', prompt)
        self.assertIn('servicios públicos', ' '.join(calls[0]['system']).lower(), 'Lleva las lecciones')
        proposals = self.env['mag.media.account.proposal'].search([('tax_year', '=', 2025), ('source', '=', 'ai')])
        self.assertEqual(len(proposals), 3)
        run = proposals.ai_run_id
        self.assertEqual(run.discarded_count, 1)
        low = proposals.filtered(lambda p: p.confidence == 'low')
        with self.assertRaises(UserError):
            proposals.action_approve()
        (proposals - low).action_approve()
        self.assertIn(self.acc_new, self.f1001.line_ids.filtered(lambda l: l.code == '5016').concept_ids.filtered(
            lambda c: c.sequence == 'M').account_ids)
        # La excluida aprobada ya no vuelve a proponerse
        accounts = {c['account'] for c in self.env['mag.media.account.proposal']._candidate_accounts(2025)}
        self.assertNotIn(self.acc_dep, accounts)

    def test_tools(self):
        Tools = self.env['mag.media.ai.tools']
        detail = json.loads(Tools._ai_tool_format_detail(format_code='1001', year=2025, concept_code='5002'))
        self.assertTrue(detail['ok'])
        self.assertIn('511025 Honorarios asesoría', detail['conceptos'][0]['columnas'][0]['cuentas'])
        lookup = json.loads(Tools._ai_tool_account_lookup(query='511025', year=2025))
        self.assertEqual(lookup['cuentas'][0]['relacionada_en'][0]['concepto'], '5002')
        partner = json.loads(Tools._ai_tool_partner_check(format_code='1001', identification='901999888', year=2025))
        self.assertFalse(partner['ok'], 'Consultas por tercero apagadas por defecto')
        self.config.allow_partner_data = True
        partner = json.loads(Tools._ai_tool_partner_check(format_code='1001', identification='901999888', year=2025))
        self.assertEqual(partner['conceptos'][0]['va_a'], 'detalle')
        saved = json.loads(Tools._ai_tool_save_lesson(title='Prueba', content='Recordar algo', kind='other'))
        self.assertEqual(self.env['mag.media.lesson'].browse(saved['leccion_id']).state, 'proposed')
        validation = json.loads(Tools._ai_tool_validate(format_code='1001', year=2025))
        self.assertTrue(validation['ok'])
        self.assertNotIn('901999888', json.dumps(validation))
        explain = json.loads(Tools._ai_tool_explain_calculation(format_code='1001', year=2025))
        self.assertTrue(any('222222222' in step for step in explain['pasos']))

    def test_tools_through_agent_and_context(self):
        agent = self.config.agent_id
        tools = agent.topic_ids.tool_ids._get_ai_tools()
        self.assertIn('mm_ai_tool_formats', tools)
        result, error = tools['mm_ai_tool_formats'][2](arguments={'year': 2025})
        self.assertIsNone(error)
        self.assertTrue(json.loads(result)['ok'])
        result, error = tools['mm_ai_tool_threshold'][2](arguments={'format_code': '1008'})
        self.assertIsNone(error)
        context = agent._build_system_context()
        self.assertTrue(any('servicios públicos' in m for m in context))
