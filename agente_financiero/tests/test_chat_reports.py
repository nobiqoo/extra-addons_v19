# -*- coding: utf-8 -*-
import io
import json

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

from ..models.gf_tools import add_months, month_start


@tagged('post_install', '-at_install')
class TestChatReports(TransactionCase):
    """Reports and files the agent hands over in the chat (gf_generar_informe, gf_exportar_informe)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Account = cls.env['account.account'].with_company(cls.company)
        income = Account.search([('company_ids', 'in', cls.company.id), ('account_type', '=', 'income')], limit=1)
        bank = Account.search([('company_ids', 'in', cls.company.id), ('account_type', '=', 'asset_cash')], limit=1)
        journal = cls.env['account.journal'].search([('company_id', '=', cls.company.id), ('type', '=', 'general')],
                                                    limit=1)
        cls.month = add_months(month_start(fields.Date.today()), -1)
        move = cls.env['account.move'].create({
            'move_type': 'entry', 'date': cls.month, 'journal_id': journal.id,
            'line_ids': [(0, 0, {'account_id': bank.id, 'debit': 2500000.0, 'name': 'test'}),
                         (0, 0, {'account_id': income.id, 'credit': 2500000.0, 'name': 'test'})],
        })
        move.action_post()
        cls.env['gf.rubro.mapping']._generate_default_mapping(cls.company)
        cls.env['gf.cube.line']._rebuild(cls.company, full=True)
        cls.user = new_test_user(cls.env, 'gf_report_user', groups='agente_financiero.group_gf_user,account.group_account_readonly')
        cls.other = new_test_user(cls.env, 'gf_report_other', groups='agente_financiero.group_gf_user,account.group_account_readonly')

    def _tools(self, user=None):
        return self.env['gf.ai.tools'].with_user(user or self.user)

    def test_topic_linked_to_agent(self):
        agent = self.env.ref('agente_financiero.ai_agent_agente_financiero')
        topic = self.env.ref('agente_financiero.ai_topic_gf_informes')
        agent.topic_ids -= topic
        self.env['ai.agent']._gf_link_topics()
        self.assertIn(topic, agent.topic_ids)
        self.assertEqual(set(topic.tool_ids.mapped('use_in_ai')), {True})

    def test_management_report(self):
        tools = self._tools()
        results = json.loads(tools._ai_tool_estado_resultados())
        sales = next(line for line in results['lineas'] if line['variable'] == 'ventas')
        summary = f"Las ventas del mes fueron {sales['actual_fmt']}."
        result = json.loads(tools.with_context(gf_tool_results=[results])._ai_tool_generar_informe(
            titulo='Informe de prueba', resumen=summary, secciones=['resultados', 'balance', 'recomendaciones'],
            comentarios={'resultados': 'Ventas estables.', 'otra': 'se ignora'},
            recomendaciones=['Revisar la cartera.']))
        self.assertTrue(result['ok'], result)
        report = self.env['gf.report'].search([('name', '=', 'Informe de prueba')])
        self.assertEqual(report.user_id, self.user)
        self.assertEqual(report.sections, 'resultados,balance,recomendaciones')
        self.assertEqual(report.comments, {'resultados': 'Ventas estables.'})
        self.assertIn('resultados', report.data)
        self.assertNotIn('flujo_caja', report.data)
        self.assertEqual(result['pdf'], f'/web/content/{report.pdf_id.id}?download=true')
        self.assertEqual(result['excel'], f'/web/content/{report.xlsx_id.id}?download=true')
        self.assertTrue(report.pdf_id.raw)
        import openpyxl  # noqa: PLC0415 - external dependency of the module
        book = openpyxl.load_workbook(io.BytesIO(report.xlsx_id.raw))
        self.assertEqual(book.sheetnames, ['Resumen', 'Resultados', 'Situación financiera'])
        self.assertEqual(book['Resultados']['B4'].value, sales['actual'])

    def test_invented_figures_are_rejected(self):
        result = json.loads(self._tools()._ai_tool_generar_informe(resumen='Las ventas fueron 987.654.321 pesos.'))
        self.assertFalse(result['ok'])
        self.assertIn('987.654.321', result['error'])
        self.assertFalse(self.env['gf.report'].search([('user_id', '=', self.user.id)]))

    def test_export_financial_reports(self):
        period = self.month.strftime('%Y-%m')
        for informe, formato in (('resultados', 'pdf'), ('situacion_financiera', 'xlsx'),
                                 ('flujo_efectivo', 'xlsx'), ('ebitda', 'pdf')):
            with self.subTest(informe=informe):
                result = json.loads(self._tools()._ai_tool_exportar_informe(
                    informe=informe, formato=formato, periodo_desde=period, periodo_hasta=period,
                    comparar='previous_period'))
                self.assertTrue(result['ok'], result)
                report = self.env['gf.report'].search([('kind', '=', 'financiero')], limit=1)
                attachment = report.pdf_id or report.xlsx_id
                self.assertEqual(result['enlace'], f'/web/content/{attachment.id}?download=true')
                self.assertTrue(attachment.raw)
                self.assertEqual(attachment.name.rsplit('.', 1)[1], formato)
        self.assertFalse(json.loads(self._tools()._ai_tool_exportar_informe(informe='otro'))['ok'])
        self.assertFalse(json.loads(self._tools()._ai_tool_exportar_informe(informe='ebitda', formato='doc'))['ok'])

    def test_reports_are_private(self):
        json.loads(self._tools()._ai_tool_generar_informe(secciones=['balance']))
        report = self.env['gf.report'].search([('user_id', '=', self.user.id)])
        self.assertTrue(report)
        with self.assertRaises(AccessError):
            report.with_user(self.other).read(['name'])
        with self.assertRaises(AccessError):
            report.pdf_id.with_user(self.other).read(['raw'])
        self.assertTrue(report.pdf_id.with_user(self.user).raw)
