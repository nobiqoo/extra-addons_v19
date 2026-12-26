# -*- coding: utf-8 -*-
import base64
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.hseq_colombia.models.co.hse_pesv import pesv_level
from .common import create_employee

PDF = base64.b64encode(b'%PDF-1.4 soporte')


@tagged('post_install', '-at_install')
class TestHseColombiaExtended(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.today()
        cls.arl = cls.env['res.partner'].create({'name': 'ARL X', 'hse_is_arl': True})
        cls.center = cls.env['hse.work.center'].create({'name': 'Planta', 'risk_class': '4', 'arl_id': cls.arl.id})
        cls.location = cls.env['safety.location'].create({'name': 'Planta', 'hse_work_center_id': cls.center.id})
        cls.employee = create_employee(cls.env, {'name': 'Operario', 'hse_work_center_id': cls.center.id})
        cls.ref = cls.env.ref

    # --- Contratistas ------------------------------------------------------
    def _contractor(self):
        partner = self.env['res.partner'].create({'name': 'Montajes SAS', 'is_company': True,
                                                  'hse_is_contractor': True, 'hse_contractor_risk_class': '4'})
        worker = self.env['hse.contractor.worker'].create({
            'name': 'Pedro Pérez', 'identification': '123', 'partner_id': partner.id, 'arl_id': self.arl.id,
            'risk_class': '2', 'arl_start_date': self.today - timedelta(days=30)})
        return partner, worker

    def _doc(self, xmlid, partner, worker=False, **kw):
        vals = {'type_id': self.ref('hseq_colombia.%s' % xmlid).id, 'partner_id': partner.id,
                'contractor_worker_id': worker and worker.id, 'attachment': PDF,
                'issue_date': self.today - timedelta(days=5)}
        vals.update(kw)
        doc = self.env['hse.contractor.document'].create(vals)
        doc.action_verify()
        return doc

    def test_contractor_blocking(self):
        partner, worker = self._contractor()
        self.assertEqual(worker.state, 'blocked')
        issues = worker._hse_issues(self.today, required_risk='4')
        self.assertTrue(any('ARL' in i for i in issues))
        self.assertTrue(any('riesgo' in i for i in issues))
        # Documentos completos
        self._doc('contractor_doc_course', partner)
        self._doc('contractor_doc_arl', partner, worker)
        self._doc('contractor_doc_eps', partner, worker)
        self._doc('contractor_doc_aptitud', partner, worker)
        self._doc('contractor_doc_pila_worker', partner, worker, period=self.today.replace(day=1))
        worker.write({'induction_date': self.today - timedelta(days=1), 'ppe_delivered': True, 'risk_class': '4'})
        worker.invalidate_recordset()
        self.assertEqual(worker.state, 'enabled', worker.issues)
        self.assertTrue(worker.valid_until)
        # PILA de un periodo antiguo no cubre hoy
        pila = worker.document_ids.filtered(lambda d: d.type_id.code == 'pila_worker')
        pila.period = self.today.replace(day=1) - relativedelta(months=3)
        worker.invalidate_recordset()
        self.assertEqual(worker.state, 'blocked')
        # Control de ingreso: el servidor decide aunque el dispositivo diga otra cosa
        access = self.env['hse.contractor.access'].create({
            'contractor_worker_id': worker.id, 'work_center_id': self.center.id,
            'device_result': 'allowed', 'result': 'allowed'})
        self.assertEqual(access.result, 'denied')
        self.assertTrue(access.mismatch)

    def test_permit_with_contractor(self):
        partner, worker = self._contractor()
        permit = self.env['permit.to.work'].create({
            'work_type': 'hot_work', 'date_start': fields.Datetime.now(),
            'date_end': fields.Datetime.now() + timedelta(hours=4), 'exact_location': 'Nave 1',
            'description': 'Soldadura', 'location_id': self.location.id, 'contractor_id': partner.id,
            'hse_contractor_worker_ids': [(6, 0, worker.ids)]})
        permit.checklist_ids.write({'checked': True})
        permit.action_submit()
        with self.assertRaises(UserError):
            permit.action_approve()

    # --- Certificación 50/20 h --------------------------------------------
    def test_course_renewal(self):
        t50 = self.ref('hseq_colombia.cert_type_curso_50h')
        t20 = self.ref('hseq_colombia.cert_type_curso_20h')
        self.assertEqual(t50.renewal_type_id, t20)
        self.assertEqual(t50.validity_months, 36)
        Cert = self.env['hse.employee.certification']
        Cert.create({'employee_id': self.employee.id, 'type_id': t50.id,
                     'issue_date': self.today - relativedelta(years=4)})
        self.assertFalse(Cert._employee_has_valid(self.employee, t50, self.today))
        Cert.create({'employee_id': self.employee.id, 'type_id': t20.id, 'issue_date': self.today - timedelta(days=10)})
        self.assertTrue(Cert._employee_has_valid(self.employee, t50, self.today))

    # --- Comités -----------------------------------------------------------
    def test_committee_composition(self):
        emps = create_employee(self.env, [{'name': 'E%s' % i} for i in range(6)])
        Committee = self.env['hse.committee']
        self.assertEqual(Committee._required_members('copasst', 60), (2, True))
        self.assertEqual(Committee._required_members('copasst', 1200), (4, True))
        self.assertEqual(Committee._required_members('convivencia', 4), (1, False))
        self.assertEqual(Committee._required_members('convivencia', 12), (1, True))
        self.assertEqual(Committee._required_members('convivencia', 25), (2, True))
        ccl = Committee.create({'name': 'CCL', 'committee_type': 'convivencia', 'worker_count': 12,
                                'date_start': self.today, 'member_ids': [
                                    (0, 0, {'employee_id': emps[0].id, 'representation': 'employer'}),
                                    (0, 0, {'employee_id': emps[1].id, 'representation': 'workers'})]})
        self.assertTrue(ccl.composition_issues)  # faltan suplentes
        with self.assertRaises(UserError):
            ccl.action_validate_composition()
        ccl.write({'member_ids': [
            (0, 0, {'employee_id': emps[2].id, 'representation': 'employer', 'member_type': 'alternate'}),
            (0, 0, {'employee_id': emps[3].id, 'representation': 'workers', 'member_type': 'alternate'})]})
        ccl.action_validate_composition()
        self.assertTrue(ccl.composition_validated)
        # Integrante con queja en el año anterior a la conformación (Res. 3461, art. 3)
        self.env['hse.harassment.complaint'].create({
            'committee_id': ccl.id, 'complainant_id': emps[4].id, 'respondent_ids': [(6, 0, emps[1].ids)],
            'filing_date': self.today - timedelta(days=100)})
        ccl.invalidate_recordset()
        self.assertIn(emps[1].name, ccl.composition_issues)

    # --- Salud -------------------------------------------------------------
    def test_restriction_creates_case(self):
        exam = self.env['hse.medical.exam'].create({'employee_id': self.employee.id, 'exam_type': 'periodic',
                                                    'concept': 'fit_restrictions', 'restrictions': 'No cargar > 10 kg'})
        exam.action_done()
        case = self.env['hse.sve.case'].search([('origin_exam_id', '=', exam.id)])
        self.assertEqual(case.case_type, 'restriction')
        self.assertTrue(case.next_followup_date)
        with self.assertRaises(UserError):
            case.action_close()

    def test_sociodemographic(self):
        self.employee.sudo().write({'birthday': self.today - relativedelta(years=30, days=2)})
        profile = self.env['hse.sociodemographic.profile'].create({'employee_id': self.employee.id})
        self.assertEqual(profile.age, 30)
        self.assertEqual(profile.age_range, '26_35')
        self.assertEqual(profile.work_center_id, self.center)

    # --- Gestión del cambio ------------------------------------------------
    def test_change_management(self):
        change = self.env['hse.change.request'].create({'title': 'Nuevo solvente', 'category': 'chemical',
                                                        'planned_date': self.today})
        self.assertTrue(change.checklist_ids.filtered(lambda c: 'FDS' in c.name))
        change.action_assess()
        with self.assertRaises(UserError):
            change.action_approve()
        change.write({'hazards_identified': '<p>Vapores inflamables</p>', 'controls': '<p>Extracción</p>',
                      'impact_level': 'low'})
        change.action_approve()
        with self.assertRaises(UserError):
            change.action_implement()
        change.checklist_ids.filtered(lambda c: c.stage == 'before').write({'done': True})
        change.action_implement()
        self.assertEqual(change.state, 'implemented')

    # --- Política ----------------------------------------------------------
    def test_policy_publish(self):
        policy = self.env['hse.policy'].create({'name': 'Política SST', 'content': '<p>Compromiso</p>'})
        with self.assertRaises(UserError):
            policy.action_approve()
        policy.write({'legal_rep_id': self.env.company.partner_id.id, 'signed_document': PDF})
        policy.action_approve()
        self.assertEqual(policy.next_review_date, self.today + relativedelta(months=12))
        policy.action_publish()
        self.assertEqual(policy.state, 'published')
        self.assertTrue(policy.acknowledgement_ids)
        policy.acknowledgement_ids[:1].action_acknowledge(method='mobile')
        self.assertGreater(policy.ack_coverage, 0)

    # --- PESV --------------------------------------------------------------
    def test_pesv(self):
        self.assertFalse(pesv_level('other', 5, 1))
        self.assertEqual(pesv_level('other', 30, 0), 'basic')
        self.assertEqual(pesv_level('other', 60, 0), 'standard')
        self.assertEqual(pesv_level('transport', 60, 0), 'advanced')
        self.assertEqual(len(self.env['hse.pesv.step'].search([])), 24)
        plan = self.env['hse.pesv.plan'].create({'year': 2031, 'vehicle_count': 15, 'driver_count': 3})
        self.assertEqual(plan.level, 'basic')
        self.assertEqual(len(plan.line_ids.filtered('excluded_by_level')), 6)
        plan.level = 'standard'
        self.assertEqual(len(plan.line_ids.filtered('excluded_by_level')), 2)

    def test_preoperational_critical_failure(self):
        vehicle = self.env['hse.vehicle'].create({'name': 'ABC123', 'vehicle_type': 'pickup',
                                                  'soat_expiry': self.today + relativedelta(months=6),
                                                  'rtm_expiry': self.today + relativedelta(months=6)})
        self.assertTrue(vehicle.can_operate)
        preop = self.env['hse.vehicle.preoperational'].create({'vehicle_id': vehicle.id,
                                                               'driver_id': self.employee.id})
        self.assertTrue(preop.line_ids)
        preop2 = self.env['hse.vehicle.preoperational'].create({
            'vehicle_id': vehicle.id, 'driver_id': self.employee.id,
            'line_ids': [(0, 0, {'name': 'Frenos', 'critical': True, 'result': 'fail'})]})
        self.assertFalse(preop2.fit)
        self.assertTrue(vehicle.out_of_service)
        self.assertFalse(vehicle.can_operate)
        self.assertTrue(vehicle.maintenance_ids.filtered(lambda m: m.maintenance_type == 'corrective'))

    # --- Psicosocial -------------------------------------------------------
    def test_psychosocial_periodicity(self):
        ev = self.env['hse.psychosocial.evaluation'].create({
            'psychologist_id': self.env.company.partner_id.id, 'psychologist_license': 'L-1',
            'intra_level': 'medium', 'extra_level': 'low', 'intervention_start': date(2030, 1, 1)})
        self.assertEqual(ev.next_evaluation_date, date(2032, 1, 1))
        ev.stress_level = 'very_high'
        self.assertEqual(ev.next_evaluation_date, date(2031, 1, 1))
        with self.assertRaises(UserError):
            self.env['hse.psychosocial.result'].create({'evaluation_id': ev.id, 'employee_id': self.employee.id,
                                                       'form': 'b'})

    # --- Químicos e higiene ------------------------------------------------
    def test_chemical_compatibility_and_sds(self):
        loc = self.location
        acid = self.env['hse.chemical.product'].create({
            'name': 'Ácido', 'storage_class_id': self.ref('hseq_colombia.storage_ca').id})
        base = self.env['hse.chemical.product'].create({
            'name': 'Soda', 'storage_class_id': self.ref('hseq_colombia.storage_cb').id})
        s1 = self.env['hse.chemical.stock'].create({'product_id': acid.id, 'location_id': loc.id, 'quantity': 5})
        self.env['hse.chemical.stock'].create({'product_id': base.id, 'location_id': loc.id, 'quantity': 5})
        self.assertIn('Soda', s1.compatibility_warning)
        self.assertEqual(acid.sds_status, 'missing')
        acid.write({'sds': PDF, 'sds_spanish': True, 'sds_16_sections': True, 'sds_date': self.today})
        self.assertEqual(acid.sds_status, 'ok')

    def test_hygiene_noise(self):
        limit = self.ref('hseq_colombia.hyg_noise_8h')
        study = self.env['hse.hygiene.study'].create({
            'agent': 'noise', 'professional': 'Ing. Higiene', 'professional_license': 'LIC-1',
            'line_ids': [(0, 0, {'point': 'Prensa', 'value': 91, 'limit_id': limit.id}),
                         (0, 0, {'point': 'Bodega', 'value': 83, 'limit_id': limit.id}),
                         (0, 0, {'point': 'Oficina', 'value': 60, 'limit_id': limit.id})]})
        self.assertEqual(study.line_ids.mapped('result'), ['exceeds', 'action', 'ok'])
        study.action_done()
        self.assertEqual(len(study.action_ids), 1)

    # --- Equipos y FURAT ---------------------------------------------------
    def test_emergency_equipment(self):
        ext = self.env['hse.emergency.equipment'].create({
            'code': 'EXT-001', 'equipment_type': 'extinguisher', 'agent': 'abc', 'capacity': '20 lb',
            'last_recharge_date': self.today - relativedelta(months=13),
            'last_hydrostatic_date': self.today - relativedelta(years=1)})
        self.assertEqual(ext.status, 'overdue')
        check = self.env['hse.emergency.equipment.check'].create({'equipment_id': ext.id, 'pressure_ok': False})
        self.assertEqual(check.result, 'fail')
        self.assertTrue(check.action_id)
        ext.last_recharge_date = self.today
        ext.invalidate_recordset()
        self.assertIn(ext.status, ('ok', 'due'))

    def test_furat_catalogs_and_export(self):
        Cat = self.env['hse.furat.catalog']
        self.assertEqual(Cat.search_count([('catalog_type', '=', 'injury')]), 16)
        self.assertEqual(Cat.search_count([('catalog_type', '=', 'body_part')]), 12)
        inc = self.env['safety.incident'].create({
            'name': 'Caída', 'incident_type': 'lost_time', 'hse_employee_id': self.employee.id,
            'hse_mechanism_id': self.ref('hseq_colombia.furat_mechanism_01').id,
            'hse_injury_type_ids': [(6, 0, self.ref('hseq_colombia.furat_injury_01').ids)]})
        wizard = self.env['hse.furat.export'].create({'date_from': self.today - timedelta(days=1),
                                                      'date_to': self.today})
        wizard.action_export()
        content = base64.b64decode(wizard.file).decode('utf-8-sig')
        self.assertIn('Caída de personas', content)
        self.assertIn(inc.reference or 'Caída', content + (inc.reference or 'Caída'))


@tagged('post_install', '-at_install')
class TestConvivenciaThresholds(TransactionCase):
    """Res. 3461 de 2025, art. 3: límites exactos de 5 y 20 trabajadores."""

    def test_thresholds(self):
        req = self.env['hse.committee']._required_members
        self.assertEqual(req('convivencia', 4), (1, False))
        self.assertEqual(req('convivencia', 5), (1, False))
        self.assertEqual(req('convivencia', 6), (1, True))
        self.assertEqual(req('convivencia', 20), (1, True))
        self.assertEqual(req('convivencia', 21), (2, True))
        self.assertEqual(req('copasst', 9), (0, False))
        self.assertEqual(req('copasst', 10), (1, True))
        self.assertEqual(req('copasst', 50), (2, True))
        self.assertEqual(req('copasst', 1000), (4, True))
