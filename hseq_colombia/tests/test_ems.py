# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestEms(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.manager = new_test_user(cls.env, 'ems_manager', groups='hseq_colombia.group_ems_manager',
                                    name='Responsable ambiental')
        cls.auditor = new_test_user(cls.env, 'ems_auditor', groups='hseq_colombia.group_ems_auditor',
                                    name='Líder ambiental')
        cls.reader = new_test_user(cls.env, 'ems_reader', groups='hseq_colombia.group_ems_user',
                                   name='Consulta ambiental')
        cls.process = cls.env['qms.process'].create({'name': 'Producción', 'code': 'MI-01'})
        cls.gestor = cls.env['res.partner'].create({'name': 'Gestor RESPEL'})

    def test_aspect_significance_and_risk(self):
        Aspect = self.env['ems.aspect']
        low = Aspect.create({'name': 'Consumo de papel', 'activity': 'Oficina', 'impact_type': 'resource_material',
                             'frequency': '2', 'severity': '1', 'extent': '1'})
        self.assertEqual(low.score, 2)
        self.assertFalse(low.significant)
        oil = Aspect.create({'name': 'Generación de aceites usados', 'activity': 'Mantenimiento',
                             'impact_type': 'hazardous_waste', 'frequency': '3', 'severity': '4', 'extent': '1',
                             'legal_requirement': True, 'process_id': self.process.id})
        self.assertTrue(oil.significant)
        with self.assertRaises(UserError):
            oil.action_approve()  # significativo sin control
        oil.operational_control = 'Almacenamiento en área con dique y entrega a gestor licenciado'
        oil.action_approve()
        oil.action_create_risk()
        self.assertEqual(oil.risk_ids.management_system, 'environment')
        positive = Aspect.create({'name': 'Reforestación', 'activity': 'RSE', 'impact_type': 'positive',
                                  'frequency': '5', 'severity': '5', 'extent': '3'})
        self.assertFalse(positive.significant)

    def test_waste_respel_flow_and_generator_category(self):
        oil = self.env.ref('hseq_colombia.waste_type_aceite_usado')
        self.assertTrue(oil.hazardous)
        last_month = fields.Date.today().replace(day=1) - relativedelta(months=1)
        record = self.env['ems.waste.record'].create({'waste_type_id': oil.id, 'quantity_kg': 1200,
                                                      'date': last_month})
        self.assertTrue(record.name.startswith('RES/'))
        self.assertEqual(self.company.ems_respel_monthly_avg, 200)
        self.assertEqual(self.company.ems_generator_category, 'medium')
        record.write({'manager_id': self.gestor.id, 'disposal': 'treatment'})
        with self.assertRaises(UserError):
            record.action_deliver()  # sin licencia del gestor
        record.manager_license = 'Res. 123 de 2024 CAR'
        record.action_deliver()
        with self.assertRaises(UserError):
            record.action_certify()
        record.certificate_number = 'CD-001'
        record.action_certify()
        self.assertEqual(record.state, 'certified')
        old = self.env['ems.waste.record'].create({'waste_type_id': oil.id, 'quantity_kg': 5,
                                                   'date': fields.Date.today() - relativedelta(months=11)})
        self.env['ems.waste.record']._cron_storage_limit()
        self.assertTrue(old.activity_ids)
        # Consumos e intensidad
        consumption = self.env['ems.consumption'].create({'resource': 'energy', 'quantity': 1000,
                                                          'production_qty': 50})
        self.assertEqual(consumption.unit, 'kWh')
        self.assertEqual(consumption.intensity, 20)

    def test_monitoring_and_blocked_equipment(self):
        eq = self.env['qms.metrology.equipment'].create({'name': 'Sonómetro', 'code': 'SON-01', 'emp': 0.5})
        self.env['qms.metrology.calibration'].create({'equipment_id': eq.id, 'measured_error': 1.0})
        self.assertEqual(eq.state, 'out_of_tolerance')
        with self.assertRaises(ValidationError):
            self.env['ems.monitoring'].create({'name': 'Lindero norte', 'monitoring_type': 'noise',
                                               'equipment_id': eq.id})
        monitoring = self.env['ems.monitoring'].create({
            'name': 'Vertimiento planta', 'monitoring_type': 'discharge',
            'line_ids': [(0, 0, {'parameter': 'pH', 'value': 9.5, 'limit_min': 6, 'limit_max': 9}),
                         (0, 0, {'parameter': 'DQO', 'value': 120, 'limit_max': 180})]})
        self.assertEqual(monitoring.noncompliant_count, 1)
        self.assertFalse(monitoring.compliant)
        ctx = monitoring.action_create_action()['context']
        action = self.env['safety.action'].with_context(ctx).create({'name': ctx['default_name']})
        self.assertEqual(action.management_system, 'environment')
        self.assertEqual(action.monitoring_id, monitoring)

    def test_emergency_scenario(self):
        scenario = self.env['ems.emergency.scenario'].create({'name': 'Derrame de ACPM', 'responsible_id': self.manager.id})
        self.env['ems.emergency.scenario']._cron_test_reminder()
        self.assertTrue(scenario.activity_ids)
        with self.assertRaises(UserError):
            scenario.action_register_test()
        scenario.lessons_learned = 'Reponer kit antiderrames'
        scenario.action_register_test()
        self.assertEqual(scenario.next_test_date, fields.Date.today() + relativedelta(months=12))

    def test_environment_audit_review_and_assessment(self):
        audit = self.env['hse.audit'].create({'management_system': 'environment'})
        self.assertEqual(set(audit.line_ids.criterion_id.mapped('management_system')), {'environment'})
        self.assertIn('14001', audit.scope)
        review = self.env['hse.management.review'].create({'management_system': 'environment',
                                                           'chaired_by': 'Gerente'})
        self.assertEqual(len(review.line_ids.filtered(lambda l: l.topic_kind == 'input')), 13)
        self.assertEqual(len(review.line_ids.filtered(lambda l: l.topic_kind == 'output')), 6)
        self.assertIn('SGA', review.name)
        assessment = self.env['qms.iso9001.assessment'].with_context(default_standard='iso14001').create({})
        self.assertEqual(len(assessment.line_ids), 31)
        self.assertIn('14001', assessment.name)
        assessment.line_ids[0].compliance_level = 'non_compliant'
        assessment.action_generate_gap_plan()
        self.assertEqual(assessment.action_ids.management_system, 'environment')
        legal = self.env['safety.regulation'].search([('category', '=', 'environment')])
        self.assertGreaterEqual(len(legal), 10)
        policy = self.env['hse.policy'].create({'name': 'Política ambiental', 'policy_type': 'environment',
                                             'content': '<p>Prevenir la contaminación.</p>'})
        self.assertEqual(policy.management_system, 'environment')

    def test_environment_change(self):
        change = self.env['hse.change.request'].create({
            'management_system': 'environment', 'title': 'Nueva caldera', 'category': 'equipment',
            'planned_date': fields.Date.today()})
        self.assertEqual(set(change.checklist_ids.template_id.mapped('management_system')), {'environment'})
        change.action_assess()
        change.write({'qms_purpose': 'Reducir consumo de gas', 'affected_process_ids': [(4, self.process.id)],
                      'impact_level': 'high'})
        with self.assertRaises(UserError):
            change.with_user(self.auditor).action_approve()
        change.with_user(self.manager).action_approve()
        self.assertEqual(change.state, 'approved')

    def test_environment_user_access(self):
        sst = self.env['safety.action'].create({'name': 'SST'})
        env_action = self.env['safety.action'].create({'name': 'Ambiental', 'management_system': 'environment'})
        visible = self.env['safety.action'].with_user(self.auditor).search([('id', 'in', (sst | env_action).ids)])
        self.assertEqual(visible, env_action)
        env = self.env(user=self.auditor)
        with Form(env['ems.aspect']) as form:
            form.name = 'Emisiones de caldera'
            form.activity = 'Generación de vapor'
            form.impact_type = 'air'
        with Form(env['hse.management.review'].with_context(default_management_system='environment'),
                  view='hseq_colombia.view_qms_review_form') as form:
            form.chaired_by = 'Gerente'
        with Form(env['hse.audit'].with_context(default_management_system='environment'),
                  view='hseq_colombia.view_qms_audit_form'):
            pass
        with Form(self.env(user=self.reader)['ems.waste.record']) as form:
            form.waste_type_id = self.env.ref('hseq_colombia.waste_type_carton')
            form.quantity_kg = 30
        for model in ('ems.aspect', 'ems.waste.record', 'ems.consumption', 'ems.monitoring', 'ems.emergency.scenario'):
            env[model].get_views([(False, 'form'), (False, 'list')])
        boards = self.env['safety.dashboard.board'].with_context(hseq_management_system='environment').get_boards()
        self.assertIn(self.env.ref('hseq_colombia.board_ems').id, [b['id'] for b in boards])
        data = self.env.ref('hseq_colombia.board_ems').with_user(self.auditor).get_board_data()
        self.assertFalse([c for c in data if c.get('error')])

    def test_settings_in_each_app(self):
        settings = self.env['res.config.settings'].create({
            'ems_significance_threshold': 40, 'ems_respel_registration': 'RESPEL-001',
            'qms_complaint_days': 10, 'hse_max_driving_hours': 9})
        settings.execute()
        self.assertEqual(self.company.ems_significance_threshold, 40)
        self.assertEqual(self.company.ems_respel_registration, 'RESPEL-001')
        self.assertEqual(self.company.qms_complaint_days, 10)
        self.assertEqual(self.company.hse_max_driving_hours, 9)
        for xmlid, module in (('action_hseq_settings_sst', 'hseq_sst'), ('action_hseq_settings_qms', 'hseq_qms'),
                              ('action_hseq_settings_ems', 'hseq_ems')):
            self.assertIn(module, self.env.ref('hseq_colombia.%s' % xmlid).context)
        arch = self.env['res.config.settings'].get_views([(False, 'form')])['views']['form']['arch']
        for app in ('hseq_sst', 'hseq_qms', 'hseq_ems'):
            self.assertIn('name="%s"' % app, arch)
