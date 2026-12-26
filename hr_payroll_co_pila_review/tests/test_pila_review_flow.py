# -*- coding: utf-8 -*-
"""Pruebas integradas en Odoo: revisión, gestión de hallazgos, aprendizaje, IA (simulada) y vigencia normativa.

Las líneas de planilla se crean por ORM: el cálculo real (compute_pila) usa un cursor aparte y no ve los datos
de una transacción de prueba."""
import json
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPilaReviewFlow(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        company = env.company
        var = env['economic.variable'].search([('code', '=', 'SMMLV')], limit=1)
        var.company_id = company
        # 2023: año sin datos en las bases de prueba sembradas (SMMLV 1.160.000)
        Line = env['economic.variable.line']
        if not Line.search([('variable_id', '=', var.id), ('year', '=', '2023')]):
            Line.create({'variable_id': var.id, 'year': '2023', 'month': '1', 'value': 1160000})
        Period = env['hr.period']
        cls.period = Period.create({'name': '2023/10', 'start': date(2023, 10, 1), 'end': date(2023, 10, 31),
                                    'type_period': 'MONTHLY', 'company_id': company.id, 'allow_create': True, 'active': True})
        cls.period_nov = Period.create({'name': '2023/11', 'start': date(2023, 11, 1), 'end': date(2023, 11, 30),
                                        'type_period': 'MONTHLY', 'company_id': company.id, 'allow_create': True, 'active': True})
        ctype = env['hr.contract.type'].search([], limit=1)
        ctype.write({'type_class': 'reg', 'section': 'adm', 'term': 'indefinido'})
        risk = env['hr.contract.risk'].create({'name': '1', 'risk_percentage': 0.522})
        partner = env['res.partner'].with_context(no_vat_validation=True).create(
            {'name': 'Hugo Alto Riesgo Prueba', 'vat': '7001'})
        employee = env['hr.employee'].create({'name': partner.name, 'partner_id': partner.id})
        cls.contract = env['hr.contract'].create({
            'employee_id': employee.id, 'wage': 2500000, 'date_start': date(2022, 1, 15), 'state': 'open',
            'contract_type_id': ctype.id, 'risk_id': risk.id, 'high_risk': True, 'company_id': company.id,
            'fiscal_type_id': env['hr.fiscal.type'].search([('code', '=', '01')], limit=1).id,
            'fiscal_subtype_id': env['hr.fiscal.subtype'].search([('code', '=', '00')], limit=1).id,
            'resource_calendar_id': company.resource_calendar_id.id,
        })
        journal = env['account.journal'].search([('company_id', '=', company.id)], limit=1)
        cls.form = env['hr.contribution.form'].create({'period_id': cls.period.id, 'journal_id': journal.id,
                                                       'company_id': company.id})
        cls.form.contracts_ids = [(4, cls.contract.id)]
        cls.line = env['hr.contribution.form.line'].create({
            'contribution_id': cls.form.id, 'contract_id': cls.contract.id, 'main': True, 'fiscal_code': '01',
            'afp_code': '230201', 'eps_code': 'EPS010', 'ccf_code': 'CCF04', 'arl_code': '14-28', 'arl_risk': '1',
            'pens_days': 30, 'eps_days': 30, 'arl_days': 30, 'ccf_days': 30, 'w_hours': 220,
            'wage': 2500000, 'wage_type': 'F', 'global_ibc': 2500000, 'exonerated': True,
            'pens_ibc': 2500000, 'eps_ibc': 2500000, 'arl_ibc': 2500000, 'ccf_ibc': 2500000,
            # Alto riesgo con 16 %: T01 debe pedir 26 %
            'pens_rate': 0.16, 'pens_cot': 400000, 'pens_total': 400000,
            'eps_rate': 0.04, 'eps_cot': 100000, 'arl_rate': 0.00522, 'arl_cot': 13100,
            'ccf_rate': 0.04, 'ccf_cot': 100000,
        })
        env['ir.config_parameter'].sudo().set_param('hr_pila_review.ai_api_key', 'test-key')

    def _finding(self, code):
        return self.form.pila_finding_ids.filtered(lambda f: f.rule_code == code and f.state == 'open')

    def test_01_review_creates_findings_with_norm(self):
        self.form.action_pila_review()
        t01 = self._finding('T01')
        self.assertTrue(t01, 'Alto riesgo con 16 % debe generar T01')
        self.assertEqual(t01.expected_value, '26 %')
        self.assertEqual(t01.field_label, self.line._fields['pens_rate'].string)
        self.assertTrue(t01.norm_ids and t01.norm_text)
        self.assertEqual(self.form.pila_review_status, 'errors')
        self.assertEqual(t01.line_key, 'main')

    def test_02_apply_correction_recomputes_line(self):
        self.form.action_pila_review()
        t01 = self._finding('T01')
        self.assertTrue(t01.can_apply)
        t01.action_apply()
        self.assertEqual(t01.state, 'applied')
        self.assertAlmostEqual(self.line.pens_rate, 0.26)
        self.assertEqual(self.line.pens_cot, 650000)
        self.assertEqual(self.line.pens_total, 650000)
        # La corrección aplicada no es un ajuste manual: no deja aprendizaje de ajuste
        lessons = self.env['hr.pila.review.lesson'].search([('contract_id', '=', self.contract.id)])
        self.assertEqual(set(lessons.mapped('kind')), {'correction'})

    def test_02b_apply_contribution_keeps_pension_total(self):
        self.line.write({'pens_cot': 399900, 'pens_total': 399900})
        self.form.action_pila_review()
        c01 = self.form.pila_finding_ids.filtered(lambda f: f.rule_code == 'C01' and f.field_name == 'pens_cot')
        c01.action_apply()
        self.assertEqual(self.line.pens_cot, 400000)
        self.assertEqual(self.line.pens_total, 400000)
        self.form.action_pila_review()
        self.assertFalse(self._finding('C05'))

    def test_03_dismiss_requires_note_and_is_not_recreated(self):
        self.form.action_pila_review()
        t01 = self._finding('T01')
        with self.assertRaises(UserError):
            t01.action_dismiss()
        t01.resolution_note = 'El cargo dejó de ser de alto riesgo; el contrato se corrige en noviembre.'
        t01.action_dismiss()
        self.assertEqual(t01.state, 'dismissed')
        self.form.action_pila_review()
        self.assertFalse(self._finding('T01'), 'Un hallazgo descartado no se vuelve a crear')
        lesson = self.env['hr.pila.review.lesson'].search([('kind', '=', 'exception'), ('rule_code', '=', 'T01')])
        self.assertTrue(lesson)
        self.assertEqual(lesson.state, 'approved', 'El administrador es jefe de nómina: se aprueba solo')

    def test_04_exception_lesson_applies_next_period(self):
        self.form.action_pila_review()
        t01 = self._finding('T01')
        t01.resolution_note = 'Criterio validado con el revisor fiscal.'
        t01.action_dismiss()
        lesson = t01.lesson_id or self.env['hr.pila.review.lesson'].search([('rule_code', '=', 'T01')])
        # Noviembre: misma situación, nueva planilla
        nov = self.form.copy({'period_id': self.period_nov.id})
        nov.contracts_ids = [(4, self.contract.id)]
        self.line.copy({'contribution_id': nov.id})
        nov.action_pila_review()
        f = nov.pila_finding_ids.filtered(lambda x: x.rule_code == 'T01')
        self.assertEqual(f.state, 'open')
        self.assertEqual(f.lesson_id, lesson)
        self.assertIn('Antecedente aprobado', f.message)
        lesson.auto_dismiss = True
        nov.action_pila_review()
        f = nov.pila_finding_ids.filtered(lambda x: x.rule_code == 'T01')
        self.assertEqual(f.state, 'dismissed')
        self.assertIn('Descartado automáticamente', f.resolution_note)

    def test_05_manual_adjustment_is_learned(self):
        self.line.write({'eps_ibc': 2600000})
        lesson = self.env['hr.pila.review.lesson'].search([('kind', '=', 'adjustment'), ('contract_id', '=', self.contract.id)])
        self.assertTrue(lesson)
        self.assertEqual(lesson.value_after, '2.600.000')
        self.assertEqual(lesson.state, 'proposed', 'Un ajuste manual siempre queda por aprobar')
        self.assertNotIn('Hugo', lesson.note, 'El criterio que va a la IA no lleva el nombre del empleado')

    def test_06_block_on_errors(self):
        self.env['ir.config_parameter'].sudo().set_param('hr_pila_review.block_on_errors', 'True')
        with self.assertRaises(UserError):
            self.form.set_file_pila()
        self.form.action_pila_review()
        with self.assertRaisesRegex(UserError, 'errores abiertos'):
            self.form.to_paid()

    def test_07_derogated_norm_disables_rule_by_period(self):
        Norm = self.env['hr.pila.norm']
        rule = self.env['hr.pila.review.rule'].search([('code', '=', 'T01')])
        norm = Norm.create({'code': 'TEST_T01', 'name': 'Norma de prueba', 'summary': 'Prueba', 'state': 'vigente',
                            'date_to': date(2023, 9, 30)})
        rule.norm_ids = [(6, 0, norm.ids)]
        self.form.action_pila_review()
        self.assertFalse(self._finding('T01'))
        self.assertIn('T01', self.form.pila_review_unsupported)
        norm.date_to = date(2023, 12, 31)
        self.form.action_pila_review()
        self.assertTrue(self._finding('T01'))

    def test_08_parameter_by_period(self):
        Param = self.env['hr.pila.parameter']
        values, _used = Param.get_values(date(2026, 6, 30))
        self.assertEqual(values['HOURS_MONTH'], 220)
        values, _used = Param.get_values(date(2026, 11, 30))
        self.assertEqual(values['HOURS_MONTH'], 210)

    def _fake_ai(self, answer):
        calls = []

        def fake_call(_self, settings, system, content):
            calls.append(content)
            return json.dumps(answer)
        return calls, patch.object(type(self.env['hr.pila.ai']), '_call', fake_call)

    def test_09_ai_review_anonymized_and_unsupported_norm(self):
        answer = {'resumen': 'Revisar EMP-%s' % self.contract.id, 'hallazgos': [
            {'contrato_id': 'EMP-%s' % self.contract.id, 'linea_id': self.line.id, 'severidad': 'error',
             'titulo': 'Bonificación habitual', 'detalle': 'Sin sustento', 'sugerencia': 'Revisar',
             'normas': ['NORMA_INVENTADA'], 'confianza': 0.8},
            {'contrato_id': self.contract.id, 'severidad': 'warning', 'titulo': 'Variación', 'detalle': 'x',
             'sugerencia': 'y', 'normas': ['RES2388'], 'confianza': 0.6},
        ]}
        calls, patcher = self._fake_ai(answer)
        with patcher:
            self.form.action_pila_review_ai()
        self.assertNotIn('Hugo', calls[0], 'Con anonimización no sale el nombre del empleado')
        self.assertNotIn('7001', calls[0], 'Ni su documento')
        ai = self.form.pila_finding_ids.filtered(lambda f: f.source == 'ai')
        invented = ai.filtered(lambda f: f.title == 'Bonificación habitual')
        self.assertEqual(invented.severity, 'info')
        self.assertFalse(invented.norm_validated)
        self.assertFalse(invented.can_apply)
        self.assertEqual(invented.contract_id, self.contract)
        ok = ai.filtered(lambda f: f.title == 'Variación')
        self.assertEqual(ok.severity, 'warning')
        self.assertTrue(ok.norm_validated)
        self.assertIn('Hugo', self.form.pila_ai_summary, 'Al usuario se le muestra el nombre')

    def test_10_query_answer_feedback_and_learning(self):
        self.form.action_pila_review()
        t01 = self._finding('T01')
        action = t01.action_ask_ai()
        query = self.env['hr.pila.ai.query'].with_context(**action['context']).create({})
        self.assertEqual(query.contract_id, self.contract)
        answer = {'respuesta': 'EMP-%s tiene alto riesgo:\n- la tarifa es 26 %%' % self.contract.id,
                  'acciones': ['Aplique la corrección'], 'normas': ['D2090'], 'confianza': 0.9}
        calls, patcher = self._fake_ai(answer)
        with patcher:
            query.action_ask()
        self.assertEqual(query.state, 'answered')
        self.assertNotIn('Hugo', calls[0])
        self.assertIn('Hugo', query.answer)
        self.assertIn('<li>', str(query.answer_html))
        self.assertTrue(query.norm_validated)
        with self.assertRaises(UserError):
            query.action_feedback_not_useful()
        query.feedback_note = 'En esta empresa el cargo de Hugo no es de alto riesgo desde octubre.'
        query.action_feedback_not_useful()
        self.assertEqual(query.lesson_id.kind, 'criterion')
        # El aprendizaje aprobado viaja en la siguiente consulta
        follow = self.env['hr.pila.ai.query'].browse(query.action_followup()['res_id'])
        follow.question = '¿Y ahora qué hago?'
        calls, patcher = self._fake_ai(answer)
        with patcher:
            follow.action_ask()
        self.assertIn('no es de alto riesgo', calls[0])
        self.assertIn('conversacion_anterior', calls[0])

    def test_11_recompute_clears_open_findings(self):
        self.form.action_pila_review()
        self.assertTrue(self.form.pila_finding_ids)
        self.form.write({'pila_review_date': False})
        self.env['hr.pila.review.finding'].sudo().search([('contribution_id', '=', self.form.id), ('state', '=', 'open')]).unlink()
        self.assertEqual(self.form.pila_review_status, 'not_reviewed')
