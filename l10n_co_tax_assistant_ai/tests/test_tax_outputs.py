# -*- coding: utf-8 -*-
import base64
import io
import json
import re
import zipfile
from datetime import date
from unittest.mock import patch

from odoo.tests import tagged

from odoo.addons.ai.utils.ai_logging import get_ai_logging_session
from odoo.addons.ai.utils.llm_api_service import LLMApiService

from .test_tax_return import TaxReturnCommon


@tagged('post_install', '-at_install')
class TestTaxOutputs(TaxReturnCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for param in ('ai.openai_key', 'ai.google_key', 'ai.anthropic_key'):
            cls.env['ir.config_parameter'].sudo().set_param(param, 'test-key')
        cls.config.write({'token_limit_return': 0, 'token_limit_month': 0})

    def _agent(self, answer):
        """Provider mock: ``answer(prompt, files)`` returns the dict the agent would send."""
        test = self
        test.prompts = []

        def request(service, llm_model, system_prompts, user_prompts, files=None, **kwargs):  # noqa: ARG001
            test.prompts.append((user_prompts[0], files))
            session = get_ai_logging_session()
            session['real_input_tokens'] += 500
            session['output_tokens'] += 100
            result = answer(user_prompts[0], files)
            return [json.dumps(result) if isinstance(result, dict) else result]
        return patch.object(LLMApiService, '_request_llm_silent', request)

    @staticmethod
    def _xlsx(content):
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            workbook = archive.read('xl/workbook.xml').decode()
            strings = archive.read('xl/sharedStrings.xml').decode() if 'xl/sharedStrings.xml' in archive.namelist() else ''
        return re.findall(r'<sheet name="([^"]+)"', workbook), strings

    def _attachment(self, action):
        return self.env['ir.attachment'].browse(int(action['url'].split('/')[3].split('?')[0]))

    # ── Papeles de trabajo y anexo ────────────────────────────────────────

    def test_workpapers_f350(self):
        self._move('in_invoice', self.vendor_company, [('Mantenimiento montacargas', 1000000, self.acc_expense,
                                                        self.tax_wh_services | self.tax_vat_ded | self.tax_vat_wh)])
        self._move('in_invoice', self.vendor_person, [('Honorarios abogada', 2000000, self.acc_expense, self.tax_wh_fees)])
        f350 = self._return('f350')
        attachment = self._attachment(f350.action_export_workpapers())
        sheets, strings = self._xlsx(base64.b64decode(attachment.datas))
        for sheet in ('Resumen', 'Cómo se calculó', 'Resumen por tercero', 'Recálculo de tarifa', 'Valores fuera de libros', 'Controles'):
            self.assertIn(sheet, sheets)
        self.assertTrue(any(name.startswith('R44') for name in sheets), 'Una hoja por renglón con valor')
        self.assertTrue(any(name.startswith('R95') for name in sheets))
        self.assertIn('Mantenimientos SAS', strings)
        self.assertIn('Abogada Pérez', strings)
        self.assertEqual(attachment.res_id, f350.id)

    def test_workpapers_f300_and_annex(self):
        self._move('out_invoice', self.customer, [('Venta', 2000000, self.acc_income, self.tax_vat_gen),
                                                  ('Sin impuesto', 100000, self.acc_income, self.env['account.tax'])])
        self._move('in_invoice', self.vendor_company, [('Tela', 500000, self.acc_expense, self.tax_vat_ded)])
        f300 = self._return('f300', 'bimonthly', 2)
        sheets, strings = self._xlsx(base64.b64decode(self._attachment(f300.action_export_workpapers()).datas))
        self.assertIn('Ventas', sheets)
        self.assertIn('Compras', sheets)
        self.assertIn('Observaciones', sheets, 'La venta sin impuesto deja una observación')
        action = f300.action_export_annex()
        pdf = self._attachment(action)
        self.assertTrue(base64.b64decode(pdf.datas).startswith(b'%PDF'))
        xlsx = self.env['ir.attachment'].search([('res_model', '=', f300._name), ('res_id', '=', f300.id),
                                                 ('name', 'like', 'Anexo%xlsx')])
        self.assertEqual(len(xlsx), 1)

    # ── Comparación con el PDF oficial (caso 12) ──────────────────────────

    def _filed_f350(self):
        self._move('in_invoice', self.vendor_company, [('Servicio', 1000000, self.acc_expense, self.tax_wh_services)])
        f350 = self._return('f350')
        f350.action_submit_review()
        f350.with_user(self.approver).action_approve()
        return f350

    def _file(self, f350, values):
        def answer(prompt, files):
            self.assertEqual(files[0]['mimetype'], 'application/pdf')
            return {'form_number': '3506000000001', 'nit': '900089420', 'year': '2026', 'period': '03', 'notes': '',
                    'lines': [{'code': code, 'value': value, 'legible': True} for code, value in values.items()]}
        with self._agent(answer):
            self.env['l10n_co.tax.return.filing.wizard'].with_user(self.approver).create({
                'return_id': f350.id, 'official_number': '3506000000001', 'filing_date': date(2026, 4, 20),
                'official_pdf': base64.b64encode(b'%PDF-1.4 formulario').decode(), 'official_pdf_name': 'F350.pdf',
            }).action_confirm()

    def test_filed_pdf_matches(self):
        f350 = self._filed_f350()
        values = {line.code: line.amount for line in f350.line_ids if line.code and line.code[:1].isdigit() and not line.is_auxiliary}
        self._file(f350, values)
        self.assertEqual(f350.state, 'filed')
        self.assertEqual(f350.filing_check_state, 'ok')

    def test_filed_pdf_with_difference(self):
        f350 = self._filed_f350()
        values = {line.code: line.amount for line in f350.line_ids if line.code and line.code[:1].isdigit() and not line.is_auxiliary}
        values['44'] = 45000
        self._file(f350, values)
        self.assertEqual(f350.filing_check_state, 'diff')
        difference = f350.observation_ids.filtered(lambda o: o.issue_type == 'transcription')
        self.assertTrue(difference.filtered(lambda o: 'Renglón 44' in o.explanation))
        self.assertEqual(difference.filtered(lambda o: 'Renglón 44' in o.explanation).difference, 5000)
        difference[:1]._decide('discarded', 'Se corrige con declaración de corrección')

    def test_filing_check_failure_does_not_block(self):
        f350 = self._filed_f350()

        def answer(prompt, files):
            raise Exception('sin conexión')
        with patch.object(LLMApiService, '_request_llm_silent', side_effect=Exception('sin conexión')):
            self.env['l10n_co.tax.return.filing.wizard'].with_user(self.approver).create({
                'return_id': f350.id, 'official_number': '3506000000001', 'filing_date': date(2026, 4, 20),
                'official_pdf': base64.b64encode(b'%PDF-1.4').decode(), 'official_pdf_name': 'F350.pdf'}).action_confirm()
        self.assertEqual(f350.state, 'filed')

    # ── Aprender un municipio desde su estatuto (caso 15) ─────────────────

    def test_learn_statute(self):
        medellin = self.medellin
        ciiu = self.env.ref('account_tax.classification_4641')

        def answer(prompt, files):
            return {
                'summary': 'Estatuto de Medellín: ICA anual, tarifas por actividad, avisos 15 %.',
                'values': [
                    {'field': 'ica_periodicity', 'value': 'annual', 'article': 'Art. 45', 'page': '12', 'confidence': 0.95},
                    {'field': 'ads_rate', 'value': '15', 'article': 'Art. 70', 'page': '20', 'confidence': 0.9},
                    {'field': 'reteica_base_services_uvt', 'value': '4', 'article': 'Art. 120', 'page': '33', 'confidence': 0.5},
                ],
                'activities': [{'ciiu': '4641', 'description': 'Comercio al por mayor de textiles', 'local_code': '203',
                                'rate_per_mil': 7.0, 'article': 'Art. 52', 'page': '15', 'confidence': 0.9}],
                'open_questions': ['No se encontró la tarifa de la sobretasa bomberil.'],
            }
        statute = self.env['ir.attachment'].create({'name': 'estatuto_medellin.pdf', 'raw': b'%PDF-1.4 estatuto',
                                                    'mimetype': 'application/pdf'})
        wizard = self.env['l10n_co.tax.statute.learn.wizard'].create({
            'city_id': medellin.id, 'date_from': date(2026, 1, 1), 'norm': 'Acuerdo 066 de 2017',
            'attachment_ids': [(6, 0, statute.ids)]})
        with self._agent(answer):
            action = wizard.action_learn()
        proposal = self.env['l10n_co.tax.statute.proposal'].browse(action['res_id'])
        self.assertEqual(len(proposal.line_ids), 3)
        self.assertFalse(proposal.line_ids.filtered(lambda l: l.field_name == 'reteica_base_services_uvt').apply,
                         'Por debajo del umbral de confianza no se marca para aplicar')
        self.assertIn('bomberil', proposal.open_questions)
        self.assertFalse(self.env['l10n_co.tax.municipality']._get_municipality(medellin, date(2026, 6, 1), self.env.company),
                         'Nada se aplica antes de aprobar')
        proposal.activity_ids.rate_per_mil = 7.5
        result = proposal.action_approve()
        municipality = self.env['l10n_co.tax.municipality'].browse(result['res_id'])
        self.assertEqual((municipality.ica_periodicity, municipality.ads_rate), ('annual', 15))
        self.assertEqual(municipality._get_activity_rate(ciiu, self.env.company)[0], 7.5)
        self.assertIn('Art. 52', municipality.activity_ids.norm)
        self.assertIn('7.5', municipality.learning_notes)
        self.assertEqual(municipality.statute_attachment_ids, statute)
        # Preguntar al estatuto
        question = self.env['l10n_co.tax.statute.question.wizard'].create({
            'municipality_id': municipality.id, 'question': '¿Los libros están exentos?'})
        with self._agent(lambda prompt, files: 'Sí, art. 60 del estatuto.'):
            question.action_ask()
        self.assertIn('art. 60', question.answer)
