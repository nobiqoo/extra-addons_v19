# -*- coding: utf-8 -*-
import base64
import io
import json
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.odone_payroll_provision_review.models.hr_provision_ai import Pseudonymizer


@tagged('post_install', '-at_install')
class TestProvisionReview(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({'provision_tolerance_amount': 1000, 'provision_tolerance_pct': 1.0,
                           'provision_ai_monthly_budget': 0.0, 'provision_ai_pseudonymize': True})
        cls.concepts = cls.env['hr.provision.concept'].search([])
        cls.ces = cls.env.ref('odone_payroll_provision_review.concept_cesantias')
        cls.prima = cls.env.ref('odone_payroll_provision_review.concept_prima')
        cls.vac = cls.env.ref('odone_payroll_provision_review.concept_vacaciones')
        cls.contract_type = cls.env['hr.contract.type'].create(
            {'name': 'Indefinido test', 'term': 'indefinido', 'type_class': 'reg', 'section': 'adm'})
        partner = cls.env['res.partner'].create({'name': 'Ana Prueba Rojas', 'vat': '99887766'})
        cls.employee = cls.env['hr.employee'].create({
            'name': 'Ana Prueba Rojas', 'partner_id': partner.id, 'identification_id': '99887766'})
        cls.contract = cls.env['hr.contract'].create({
            'name': 'Contrato test', 'employee_id': cls.employee.id, 'wage': 2500000,
            'contract_type_id': cls.contract_type.id, 'date_start': date(2026, 1, 1),
            'resource_calendar_id': cls.company.resource_calendar_id.id, 'company_id': cls.company.id})
        cls.review = cls.env['hr.provision.review'].create({
            'date_from': date(2026, 1, 1), 'date_to': date(2026, 10, 31), 'provision_model': 'consolidation'})
        cls.account = cls.env['account.account'].create(
            {'code': '261098', 'name': 'Provisión test', 'account_type': 'liability_current'})
        cls.agent = cls.env.ref('odone_payroll_provision_review.ai_agent_provision_openai')
        cls.company.provision_ai_agent_id = cls.agent

    def _line(self, concept, **vals):
        values = {
            'review_id': self.review.id, 'employee_id': self.employee.id, 'contract_id': self.contract.id,
            'concept_id': concept.id, 'provision_model': 'consolidation', 'wage': 2500000,
            'wage_type': 'ordinario', 'simulated': True, 'accounting_group_leader': True,
            'contract_type_id': self.contract_type.id, 'transport_aid_included': concept.includes_transport_aid,
        }
        values.update(vals)
        if 'account_id' not in vals:
            values.update(account_id=self.account.id, partner_id=self.employee.partner_id.id,
                          accounting_balance=values.get('closing_balance', 0.0))
        return self.env['hr.provision.review.line'].with_context(provision_unlock=True).create(values)

    def _rules(self, line):
        self.review._evaluate_rules(line)
        self.review._evaluate_rules(line, final=True)
        return set(line.issue_ids.mapped('rule_code'))

    # ------------------------------------------------------------------
    # Rules
    # ------------------------------------------------------------------

    def test_rule_difference_against_obligation(self):
        line = self._line(self.ces, period_provision=2000000, closing_balance=2000000,
                          recomputed_obligation=2266667, diff_recomputed=266667)
        codes = self._rules(line)
        self.assertIn('PRV-002', codes)
        issue = line.issue_ids.filtered(lambda i: i.rule_code == 'PRV-002')
        self.assertEqual(issue.severity, 'error')
        self.assertAlmostEqual(issue.expected_value, 2266667)
        self.assertAlmostEqual(issue.actual_value, 2000000)
        self.assertEqual(line.status, 'error')

    def test_rule_within_tolerance(self):
        line = self._line(self.ces, period_provision=2266000, closing_balance=2266000,
                          recomputed_obligation=2266667, diff_recomputed=667)
        self.assertNotIn('PRV-002', self._rules(line))
        self.assertEqual(line.status, 'ok')

    def test_rule_accounting_difference(self):
        account = self.env['account.account'].create(
            {'code': '261099', 'name': 'Provisión test', 'account_type': 'liability_current'})
        line = self._line(self.ces, period_provision=4500000, closing_balance=4500000,
                          recomputed_obligation=4500000, account_id=account.id,
                          partner_id=self.employee.partner_id.id, accounting_balance=5000000, diff_accounting=500000)
        self.assertIn('PRV-003', self._rules(line))
        issue = line.issue_ids.filtered(lambda i: i.rule_code == 'PRV-003')
        self.assertAlmostEqual(issue.difference, 500000)

    def test_rule_salary_change_percentage_model(self):
        line = self._line(self.ces, provision_model='percentage', salary_changed=True, period_provision=2500000,
                          closing_balance=2500000, recomputed_obligation=3000000, diff_recomputed=500000)
        self.assertIn('PRV-008', self._rules(line))

    def test_rule_integral_and_retired(self):
        integral = self._line(self.prima, wage_type='integral', period_provision=1833333, closing_balance=1833333,
                              recomputed_obligation=0, diff_recomputed=-1833333)
        self.assertIn('PRV-006', self._rules(integral))
        retired = self._line(self.vac, retired=True, simulated=False, closing_balance=933333)
        codes = self._rules(retired)
        self.assertIn('PRV-005', codes)
        self.assertNotIn('PRV-002', codes, "PRV-005 reports the retired contracts")

    def test_rule_unpaid_leave_not_discounted(self):
        line = self._line(self.prima, unpaid_leave_days_period=10, days_unpaid=0, period_provision=100,
                          closing_balance=100, recomputed_obligation=100)
        self.assertIn('PRV-011', self._rules(line))

    def test_rule_transport_aid_in_vacation(self):
        line = self._line(self.vac, transport_aid_included=True, transport_aid_amount=220000,
                          period_provision=100, closing_balance=100, recomputed_obligation=100)
        self.assertIn('PRV-009', self._rules(line))

    def test_inactive_and_company_rule(self):
        rule = self.env.ref('odone_payroll_provision_review.rule_prv_002')
        override = rule.copy({'company_id': self.company.id, 'active': False})
        line = self._line(self.ces, closing_balance=2000000, recomputed_obligation=2266667, diff_recomputed=266667)
        self.assertNotIn('PRV-002', self._rules(line))
        override.active = True
        override.severity = 'warning'
        line2 = self._line(self.prima, closing_balance=2000000, recomputed_obligation=2266667, diff_recomputed=266667)
        self._rules(line2)
        self.assertEqual(line2.issue_ids.filtered(lambda i: i.rule_code == 'PRV-002').severity, 'warning')

    def test_cycle_ledger(self):
        """Cesantías by calendar year, prima by semester; the January consignment pays last year."""
        def row(concept, end, kind, signed, code='PRV'):
            return {'concept': concept, 'end': end, 'start': end.replace(day=1), 'kind': kind,
                    'signed': signed, 'code': code}
        ces = [
            row(self.ces, date(2024, 12, 31), 'provision', 900),     # two cycles back: ignored
            row(self.ces, date(2025, 1, 31), 'payment', -900, 'CES'),  # pays 2024: ignored
            row(self.ces, date(2025, 6, 30), 'provision', 500),
            row(self.ces, date(2025, 12, 31), 'provision', 500),
            row(self.ces, date(2026, 1, 31), 'payment', -1000, 'CES'),
            row(self.ces, date(2026, 3, 31), 'provision', 300),
            row(self.ces, date(2026, 5, 31), 'payment', -100, 'CES_PART'),
        ]
        opening, period = self.review._split_ledger(self.ces, ces, date(2026, 9, 30))
        self.assertEqual(opening, 1000)
        self.assertEqual(opening + sum(r['signed'] for r in period), 200)
        # Consignment paid in the December payroll: it pays the year in course
        early = [row(self.ces, date(2025, 6, 30), 'provision', 500),
                 row(self.ces, date(2025, 12, 31), 'payment', -500, 'CES')]
        opening, period = self.review._split_ledger(self.ces, early, date(2026, 9, 30))
        self.assertEqual(opening, 0)
        prima = [row(self.prima, date(2026, 5, 31), 'provision', 600),
                 row(self.prima, date(2026, 6, 30), 'payment', -600, 'PRIMA'),
                 row(self.prima, date(2026, 8, 31), 'provision', 250)]
        opening, period = self.review._split_ledger(self.prima, prima, date(2026, 9, 30))
        self.assertEqual((opening, sum(r['signed'] for r in period)), (0, 250))

    def test_rule_prior_balance(self):
        """Balance of previous years in the account: alert apart, not compared with the cycle."""
        line = self._line(self.ces, closing_balance=750000, recomputed_obligation=750000,
                          accounting_total=1250000, accounting_prior_balance=500000)
        codes = self._rules(line)
        self.assertIn('PRV-019', codes)
        self.assertNotIn('PRV-003', codes)
        vacations = self._line(self.vac, closing_balance=400000, recomputed_obligation=400000,
                               accounting_prior_balance=500000)
        self.assertNotIn('PRV-019', self._rules(vacations), 'Vacations are compared accumulated')

    def test_manual_entries_hint(self):
        """A difference against the accounting points to the entries that do not come from payroll."""
        line = self._line(self.vac, closing_balance=1500000, recomputed_obligation=1000000, diff_recomputed=-500000,
                          accounting_balance=1000000, diff_accounting=-500000, manual_entries_amount=-500000,
                          manual_entries='NAC/2026/01/0013 del 2026-01-28, débito 500.000,00 «VACACIONES ANTICIPADAS»')
        self._rules(line)
        for code in ('PRV-002', 'PRV-003'):
            message = line.issue_ids.filtered(lambda i, c=code: i.rule_code == c).message
            self.assertIn('Posible causa: asientos manuales', message)
            self.assertIn('NAC/2026/01/0013', message)

    def test_python_rule(self):
        self.env['hr.provision.rule'].create({
            'code': 'LEC-T01', 'name': 'Saldo mayor a un millón', 'severity': 'info',
            'python_code': "result = {'message': 'grande', 'actual': line.closing_balance} "
                           "if line.closing_balance > 1000000 else False",
        })
        line = self._line(self.ces, closing_balance=2000000, recomputed_obligation=2000000)
        self.assertIn('LEC-T01', self._rules(line))
        # A rule that fails to evaluate also creates an issue with its code: check it ran
        self.assertEqual(line.issue_ids.filtered(lambda i: i.rule_code == 'LEC-T01').message, 'grande')

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------

    def test_justification_required_and_approval(self):
        line = self._line(self.ces, closing_balance=2000000, recomputed_obligation=2266667, diff_recomputed=266667)
        self._rules(line)
        self.review.state = 'computed'
        with self.assertRaises(UserError):
            self.review.action_approve()
        issues = line.issue_ids.filtered(lambda i: i.state == 'open')
        with self.assertRaises(UserError):
            issues._resolve('justified', '  ')
        issues._resolve('justified', 'Diferencia por redondeo aprobada por el contador')
        self.assertTrue(all(i.user_id == self.env.user for i in issues))
        self.assertTrue(all(i.resolution_date for i in issues))
        result = self.review.action_approve()
        self.assertEqual(self.review.state, 'approved')
        self.assertTrue(result is True or result.get('res_model') == 'hr.provision.approve.wizard')
        with self.assertRaises(UserError):
            self.env['hr.provision.review.line'].browse(line.id).write({'closing_balance': 1})
        with self.assertRaises(UserError):
            self.review.action_compute()
        self.review._reopen('Ajuste de la nómina de octubre')
        self.assertEqual(self.review.state, 'in_review')

    def test_warnings_need_confirmation(self):
        line = self._line(self.ces, provision_model='percentage', salary_changed=True, closing_balance=2500000,
                          recomputed_obligation=2500000)
        self.env['hr.provision.review.issue'].with_context(provision_unlock=True).create({
            'review_id': self.review.id, 'line_id': line.id, 'rule_code': 'PRV-012', 'severity': 'warning',
            'message': 'Variación'})
        self.review.state = 'computed'
        action = self.review.action_approve()
        self.assertEqual(action['res_model'], 'hr.provision.approve.wizard')
        self.assertEqual(self.review.state, 'computed')
        self.review.with_context(provision_confirm_warnings=True).action_approve()
        self.assertEqual(self.review.state, 'approved')

    def test_justifications_survive_recompute(self):
        line = self._line(self.ces, closing_balance=2000000, recomputed_obligation=2266667, diff_recomputed=266667)
        self._rules(line)
        justified = len(line.issue_ids)
        self.assertTrue(justified)
        line.issue_ids._resolve('justified', 'Conservar')
        self.review._prepare_compute(self.contract)
        self.assertFalse(self.review.line_ids)
        line = self._line(self.ces, closing_balance=2000000, recomputed_obligation=2266667, diff_recomputed=266667)
        self._rules(line)
        restored = self.review._restore_justifications()
        self.assertEqual(restored, justified)
        issue = line.issue_ids.filtered(lambda i: i.rule_code == 'PRV-002')
        self.assertEqual(issue.state, 'justified')
        self.assertEqual(issue.justification, 'Conservar')

    # ------------------------------------------------------------------
    # Excel
    # ------------------------------------------------------------------

    def test_excel_has_eight_sheets(self):
        self._line(self.ces, closing_balance=2000000, recomputed_obligation=2266667, diff_recomputed=266667)
        self._line(self.prima, closing_balance=1000000, recomputed_obligation=1000000)
        attachment = self.review._generate_xlsx()
        import openpyxl  # noqa: PLC0415
        workbook = openpyxl.load_workbook(io.BytesIO(base64.b64decode(attachment.datas)))
        self.assertEqual(workbook.sheetnames, ['Resumen', 'Detalle', 'Traza', 'Movimientos', 'Conciliación contable',
                                               'Inconsistencias', 'Análisis IA', 'Parámetros'])
        detail = workbook['Detalle']
        self.assertTrue(str(detail['T2'].value).startswith('='), "Closing balance is a live formula")
        self.assertEqual(detail.freeze_panes, 'C2')

    # ------------------------------------------------------------------
    # AI
    # ------------------------------------------------------------------

    def test_pseudonymizer(self):
        pseudo = Pseudonymizer(self.env, self.employee, True)
        code = pseudo.label(self.employee)
        self.assertRegex(code, r'^EMP-\d{5}$')
        hidden = pseudo.hide('¿Por qué subió la prima de ana prueba rojas, cédula 99887766?')
        self.assertNotIn('Ana Prueba', hidden)
        self.assertNotIn('99887766', hidden)
        self.assertEqual(pseudo.leaked(hidden), [])
        self.assertIn('Ana Prueba Rojas', pseudo.restore(f'La prima de {code} subió'))

    def test_ai_analysis_with_tools(self):
        line = self._line(self.ces, closing_balance=2000000, recomputed_obligation=2266667, diff_recomputed=266667)
        lesson = self.env['hr.provision.ai.lesson'].create({
            'name': 'Licencia de maternidad en prima', 'description': 'Revisar la base de prima', 'state': 'approved',
            'concept_ids': [(6, 0, self.ces.ids)]})
        sent = {}

        def fake_generate(agent, prompt, chat_history=None, extra_system_context=''):
            # The tools run with the context the request gives to the agent
            tools = agent.env['hr.provision.ai.tools']
            sent['system'] = extra_system_context
            summary = json.loads(tools._ai_tool_get_review_summary())
            trace = json.loads(tools._ai_tool_get_line_trace(line_id=line.id))
            sent['employee'] = trace['line']['employee']
            self.assertEqual(summary['review'], self.review.name)
            return [json.dumps({
                'summary': f"La cesantía de {trace['line']['employee']} está subprovisionada.",
                'findings': [{'line_id': line.id, 'severity': 'error', 'title': 'Subprovisión',
                              'probable_cause': 'Falta provisionar octubre', 'action': 'Revisar nómina',
                              'legal_ref': 'CST art. 249', 'lesson_id': lesson.id}],
                'lessons_applied': [{'lesson_id': lesson.id, 'applied': True, 'result': 'Sin casos'}],
            })]

        request = self.env['hr.provision.ai.request']._enqueue('analyze', self.review)
        with patch.object(type(self.agent), '_generate_response', fake_generate):
            request.action_process_now()
        self.assertEqual(request.state, 'done', request.error)
        self.assertTrue(sent['employee'].startswith('EMP-'), "Tools send pseudonyms")
        self.assertIn(f'[lección {lesson.id}]', sent['system'])
        self.assertFalse(request.personal_data_found)
        self.assertTrue(request.anonymized)
        issue = self.review.issue_ids.filtered(lambda i: i.origin == 'ai')
        self.assertEqual(issue.line_id, line)
        self.assertEqual(issue.lesson_id, lesson)
        self.assertAlmostEqual(issue.expected_value, 2266667, msg="Numbers come from the line, not from the AI")
        self.assertIn('Ana Prueba Rojas', str(self.review.ai_summary), "Pseudonyms restored in the answer")
        self.assertEqual(lesson.hits, 1)
        self.assertEqual(lesson.times_applied, 1)
        self.assertEqual(request.provider, 'openai')

    def test_ai_fallback_and_budget(self):
        second = self.agent.copy({'name': 'Respaldo'})
        self.company.provision_ai_fallback_agent_ids = second
        calls = []

        def flaky(agent, prompt, chat_history=None, extra_system_context=''):
            calls.append(agent.id)
            if agent == self.agent:
                raise UserError('proveedor caído')
            return ['Respuesta del respaldo']

        thread = self.env['hr.provision.ai.thread']._get_or_create(self.review, self.env['hr.provision.review.line'])
        thread.question = '¿Cómo se calcularon las cesantías?'
        thread.action_ask()
        request = self.env['hr.provision.ai.request'].search([('thread_id', '=', thread.id)])
        with patch.object(type(self.agent), '_generate_response', flaky):
            request.action_process_now()
        self.assertEqual(calls, [self.agent.id, second.id])
        self.assertEqual(request.used_agent_id, second)
        self.assertIn('ERROR', request.attempts)
        self.assertIn('Respuesta del respaldo', thread.message_ids.mapped('content'))

        request.cost = 10.0
        self.company.provision_ai_monthly_budget = 5.0
        blocked = self.env['hr.provision.ai.request']._enqueue('analyze', self.review)
        with patch.object(type(self.agent), '_generate_response', flaky):
            blocked.action_process_now()
        self.assertEqual(blocked.state, 'blocked')

    def test_lesson_flow_and_rule_conversion(self):
        line = self._line(self.prima, closing_balance=1000000, recomputed_obligation=1000000)
        wizard = self.env['hr.provision.lesson.wizard'].create({
            'kind': 'missed', 'line_id': line.id, 'draft_with_ai': True,
            'report': 'A Ana Prueba Rojas con licencia de maternidad la base de prima debía incluir el salario.'})
        action = wizard.action_confirm()
        lesson = self.env['hr.provision.ai.lesson'].browse(action['res_id'])
        self.assertTrue(lesson.drafting)
        request = self.env['hr.provision.ai.request'].search([('lesson_id', '=', lesson.id)])

        def draft(agent, prompt, chat_history=None, extra_system_context=''):
            self.assertNotIn('Ana Prueba Rojas', prompt)
            return [json.dumps({'name': 'Licencia de maternidad en la base de prima',
                                'description': 'Con licencia de maternidad la base de prima incluye el salario.',
                                'expected_behavior': 'Verificar la base de prima en meses con licencia.',
                                'legal_ref': 'CST art. 306', 'concept_codes': ['prima'],
                                'event_types': ['maternity'], 'proposed_condition': 'line.days_unpaid > 0',
                                'proposed_threshold': 0})]

        with patch.object(type(self.agent), '_generate_response', draft):
            request.action_process_now()
        self.assertEqual(lesson.state, 'draft')
        self.assertFalse(lesson.drafting)
        self.assertEqual(lesson.event_types, 'maternity')
        lesson.action_approve()
        self.assertEqual(lesson.state, 'approved')
        action = lesson.action_convert_to_rule()
        rule = self.env['hr.provision.rule'].browse(action['res_id'])
        self.assertEqual(lesson.state, 'rule')
        self.assertEqual(rule.lesson_id, lesson)
        self.assertFalse(rule.active, "The rule from a lesson starts inactive until reviewed")

    def test_tools_only_read_own_review(self):
        other = self.env['hr.provision.review'].create({'date_from': date(2026, 1, 1), 'date_to': date(2026, 6, 30)})
        line_other = self.env['hr.provision.review.line'].with_context(provision_unlock=True).create({
            'review_id': other.id, 'employee_id': self.employee.id, 'contract_id': self.contract.id,
            'concept_id': self.ces.id})
        request = self.env['hr.provision.ai.request'].create({'kind': 'chat', 'review_id': self.review.id})
        tools = self.env['hr.provision.ai.tools'].with_context(provision_ai_request_id=request.id)
        result = json.loads(tools._ai_tool_get_line_trace(line_id=line_other.id))
        self.assertIn('error', result)


@tagged('post_install', '-at_install')
class TestProvisionReviewInactiveCron(TransactionCase):
    """Neutralized databases deactivate the crons: the review must not stay stuck."""

    def test_manual_batches_and_cancel(self):
        cron = self.env.ref('odone_payroll_provision_review.ir_cron_provision_review_compute')
        cron.active = False
        review = self.env['hr.provision.review'].create(
            {'date_from': date(2026, 1, 1), 'date_to': date(2026, 10, 31), 'batch_size': 1})
        self.assertFalse(review.compute_cron_active)
        contracts = self.env['hr.contract'].browse()
        calls = []

        def fake_get_contracts(rec):
            return rec.env['hr.contract'].search([], limit=3) or contracts

        def fake_batch(rec, batch):
            calls.append(batch.ids)

        model = type(self.env['hr.provision.review'])
        with patch.object(model, '_get_contracts', fake_get_contracts), \
                patch.object(model, '_compute_batch', fake_batch), \
                patch.object(model, '_finalize_compute', lambda rec: rec.write({'state': 'computed'})):
            found = review._get_contracts()
            if len(found) < 2:
                self.skipTest('Se necesitan al menos 2 contratos')
            review.action_compute()
            self.assertEqual(review.state, 'computing', 'More contracts than the batch: background path')
            self.assertFalse(calls, 'Nothing runs while the cron is inactive')
            while review.state == 'computing':
                review.action_process_batch()
            self.assertEqual(review.state, 'computed')
            self.assertEqual(sum(len(c) for c in calls), len(found))
            review.state = 'draft'
            review.action_compute()
            review.action_cancel_compute()
            self.assertEqual(review.state, 'draft')
            self.assertFalse(review.pending_contract_ids)
