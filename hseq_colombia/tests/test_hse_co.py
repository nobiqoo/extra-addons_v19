# -*- coding: utf-8 -*-
from datetime import date, datetime, timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.hseq_colombia.models.co.hse_hazard_matrix import gtc45_risk_level
from odoo.addons.hseq_colombia.models.co.utils import add_business_days
from .common import create_employee


@tagged('post_install', '-at_install')
class TestHseColombia(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.arl = cls.env['res.partner'].create({'name': 'ARL Prueba', 'is_company': True, 'hse_is_arl': True})
        cls.center = cls.env['hse.work.center'].create({
            'name': 'Planta', 'risk_class': '3', 'arl_id': cls.arl.id})
        cls.employee = create_employee(cls.env, {'name': 'Operario', 'hse_work_center_id': cls.center.id})
        cls.supervisor = create_employee(cls.env, {'name': 'Supervisor'})

    # --- Datos normativos -------------------------------------------------
    def test_standards_data(self):
        standards = self.env['hse.standard'].search([])
        self.assertEqual(len(standards), 60)
        self.assertAlmostEqual(sum(standards.mapped('weight')), 100.0)

    def test_employee_inherits_center(self):
        self.assertEqual(self.employee.hse_risk_class, '3')
        self.assertEqual(self.employee.hse_arl_id, self.arl)

    # --- Autoevaluación Res. 0312 ----------------------------------------
    def test_assessment_group_and_scoring(self):
        Assessment = self.env['hse.self.assessment']
        a = Assessment.create({'year': 2030, 'worker_count': 8, 'risk_class': '2'})
        self.assertEqual(a.standard_group, '7')
        excluded = a.line_ids.filtered('excluded_by_group')
        self.assertEqual(len(excluded), 60 - 8)
        self.assertTrue(all(excluded.mapped('justification')))
        # Todo lo exigido cumple -> 100 %
        (a.line_ids - excluded).write({'result': 'compliant'})
        self.assertAlmostEqual(a.score, 100.0)
        self.assertEqual(a.valuation, 'acceptable')
        # Un ítem de 4 % no cumple -> 96 %
        a.line_ids.filtered(lambda l: l.code == '4.1.1').result = 'non_compliant'
        self.assertAlmostEqual(a.score, 96.0)
        a.action_generate_improvement_plan()
        self.assertEqual(len(a.action_ids), 1)
        # Al pasar a riesgo IV aplican los 60 y los excluidos quedan sin evaluar
        a.risk_class = '4'
        self.assertEqual(a.standard_group, '60')
        self.assertEqual(a.pending_count, 60 - 8)

    def test_assessment_valuation_limits(self):
        a = self.env['hse.self.assessment'].create({'year': 2031, 'worker_count': 100, 'risk_class': '1'})
        self.assertEqual(a.standard_group, '60')
        a.line_ids.write({'result': 'compliant'})
        # Quitar exactamente 15 puntos -> 85 % = moderadamente aceptable (art. 28: "mayor a 85" es aceptable)
        codes = ['5.1.1', '5.1.2', '1.2.1', '1.2.2', '1.2.3']  # 5+5+2+2+2 = 16
        a.line_ids.filtered(lambda l: l.code in codes[:2] + ['4.1.4', '4.1.3']).write({'result': 'non_compliant'})
        # 5 + 5 + 4 + 3 = 17 -> 83 %
        self.assertAlmostEqual(a.score, 83.0)
        self.assertEqual(a.valuation, 'moderate')
        a.line_ids.filtered(lambda l: l.code == '4.1.3').result = 'compliant'
        a.line_ids.filtered(lambda l: l.code == '6.1.1').result = 'non_compliant'
        a.line_ids.filtered(lambda l: l.code == '6.1.2').result = 'non_compliant'
        a.line_ids.filtered(lambda l: l.code == '6.1.3').result = 'compliant'
        # 5 + 5 + 4 + 1.25 + 1.25 = 16.5 -> 83.5 ; ajustar a 85 exacto
        a.line_ids.filtered(lambda l: l.code in ('6.1.1', '6.1.2', '4.1.4')).write({'result': 'compliant'})
        a.line_ids.filtered(lambda l: l.code in ('1.2.1', '1.2.2', '1.1.1', '1.1.2')).write({'result': 'non_compliant'})
        # 5 + 5 + 2 + 2 + 0.5 + 0.5 = 15 -> 85 %
        self.assertAlmostEqual(a.score, 85.0)
        self.assertEqual(a.valuation, 'moderate')
        a.line_ids.write({'result': 'non_compliant'})
        self.assertEqual(a.valuation, 'critical')
        with self.assertRaises(UserError):
            a.line_ids[0].result = 'not_applicable'
            a.line_ids[0].justification = False
            a.action_done()

    # --- GTC 45 -------------------------------------------------------------
    def test_gtc45(self):
        matrix = self.env['hse.hazard.matrix'].create({'name': 'Matriz'})
        cls = self.env['hse.hazard.classification'].search([], limit=1)
        line = self.env['hse.hazard.matrix.line'].create({
            'matrix_id': matrix.id, 'process': 'Producción', 'activity': 'Corte',
            'classification_id': cls.id, 'description': 'Atrapamiento',
            'nd': '6', 'ne': '4', 'nc': '25'})
        self.assertEqual(line.np_value, 24)
        self.assertEqual(line.np_level, 'MA')
        self.assertEqual(line.nr_value, 600)
        self.assertEqual(line.nr_level, 'I')
        self.assertEqual(line.acceptability, 'No aceptable')
        self.assertEqual(gtc45_risk_level(500), 'II')
        self.assertEqual(gtc45_risk_level(150), 'II')
        self.assertEqual(gtc45_risk_level(120), 'III')
        self.assertEqual(gtc45_risk_level(40), 'III')
        self.assertEqual(gtc45_risk_level(20), 'IV')
        matrix.action_approve()
        self.assertEqual(matrix.count_i, 1)

    # --- Plazos en días hábiles --------------------------------------------
    def test_business_days_with_holiday(self):
        """Festivo cargado en hora de Bogotá; no debe invadir el día siguiente."""
        self.company.resource_calendar_id.tz = 'America/Bogota'
        thursday = date(2030, 1, 3)
        self.assertEqual(add_business_days(self.env, self.company, thursday, 2), date(2030, 1, 7))
        # Lunes 7 festivo: 00:00–23:59 de Bogotá = 05:00 UTC del 7 a 04:59 UTC del 8
        self.env['resource.calendar.leaves'].create({
            'name': 'Festivo', 'calendar_id': self.company.resource_calendar_id.id,
            'date_from': datetime(2030, 1, 7, 5, 0), 'date_to': datetime(2030, 1, 8, 4, 59, 59)})
        self.assertEqual(add_business_days(self.env, self.company, thursday, 2), date(2030, 1, 8))
        # Calendario en UTC (caso real frecuente): debe dar lo mismo
        self.company.resource_calendar_id.tz = 'UTC'
        self.company.partner_id.tz = False
        self.assertEqual(add_business_days(self.env, self.company, thursday, 2), date(2030, 1, 8))

    def test_event_local_date(self):
        """Un AT a las 10 p. m. en Bogotá es del mismo día, aunque en UTC ya sea el siguiente."""
        self.company.resource_calendar_id.tz = 'America/Bogota'
        inc = self.env['safety.incident'].create({
            'name': 'AT nocturno', 'incident_type': 'lost_time', 'hse_employee_id': self.employee.id,
            'date': datetime(2026, 3, 6, 3, 0)})  # viernes 5 de marzo, 10 p. m. en Bogotá
        self.assertEqual(inc.hse_investigation_deadline, date(2026, 3, 20))  # 5 + 15
        self.assertEqual(inc.hse_report_deadline, date(2026, 3, 9))  # lunes 9

    # --- Accidente de trabajo ----------------------------------------------
    def test_work_accident_flow(self):
        inc = self.env['safety.incident'].create({
            'name': 'Corte en mano', 'incident_type': 'lost_time', 'severity': 'moderate',
            'hse_employee_id': self.employee.id,
            'date': fields.Datetime.now() - timedelta(days=10)})
        self.assertEqual(inc.hse_event_class, 'work_accident')
        self.assertEqual(inc.hse_at_severity, 'mild')
        self.assertEqual(inc.hse_arl_id, self.arl)
        self.assertTrue(inc.hse_report_deadline)
        self.assertTrue(inc.hse_report_overdue)
        self.assertIn(inc, self.env['safety.incident'].search([('hse_report_overdue', '=', True)]))
        inc.action_investigate()
        inc.action_require_action()
        inc.action_resolve()
        inc.preventive_measures = 'Guardas en la máquina'
        with self.assertRaises(UserError):
            inc.action_close()  # falta reporte ARL, equipo y causas
        inc.write({
            'hse_arl_report_date': fields.Date.today(),
            'hse_inv_supervisor_id': self.supervisor.id, 'hse_inv_copasst_id': self.supervisor.id,
            'hse_inv_sst_id': self.supervisor.id,
            'hse_immediate_conditions': 'Máquina sin guarda', 'hse_basic_job': 'Mantenimiento deficiente',
        })
        self.assertFalse(inc.hse_report_overdue)
        with self.assertRaises(UserError):
            inc.action_close()  # faltan los catálogos FURAT (Res. 156 de 2005)
        Cat = self.env['hse.furat.catalog']
        inc.write({
            'hse_injury_type_ids': [(6, 0, Cat.search([('catalog_type', '=', 'injury')], limit=1).ids)],
            'hse_body_part_ids': [(6, 0, Cat.search([('catalog_type', '=', 'body_part')], limit=1).ids)],
            'hse_agent_id': Cat.search([('catalog_type', '=', 'agent')], limit=1).id,
            'hse_mechanism_id': Cat.search([('catalog_type', '=', 'mechanism')], limit=1).id,
        })
        inc.action_close()
        self.assertEqual(inc.state, 'closed')

    def _payroll_leave(self, category_type, date_start, date_end, **vals):
        """Ausencia validada de la nómina colombiana (hr_payroll_co)."""
        if not getattr(self, 'contract', False):
            # El contrato de hr_payroll_co exige todo el catálogo de seguridad social (ciudad, ARL,
            # CCF, EPS...): aquí solo importa la ausencia, así que se inserta con lo mínimo.
            self.env.cr.execute("""
                INSERT INTO hr_contract (name, employee_id, company_id, resource_calendar_id,
                                         schedule_pay, wage, date_start, state, active)
                VALUES ('Contrato operario', %s, %s, %s, 'MONTHLY', 1500000, '2026-01-01', 'open', true)
                RETURNING id""", (self.employee.id, self.company.id, self.company.resource_calendar_id.id))
            self.contract = self.env['hr.contract'].browse(self.env.cr.fetchone()[0])
        leave_type = self.env['hr.leave.type'].create({
            'name': 'Incapacidad %s' % category_type, 'code': 'HSE_%s' % category_type,
            'category': 'earnings', 'category_type': category_type, **vals.pop('type_vals', {})})
        leave = self.env['hr.leave'].create({
            'contract_id': self.contract.id, 'leave_type_id': leave_type.id,
            'date_start': date_start, 'date_end': date_end, **vals})
        leave.state = 'validated'
        return leave

    def test_incapacity_calendar_days(self):
        inc = self.env['safety.incident'].create({'name': 'AT', 'incident_type': 'lost_time',
                                                  'hse_employee_id': self.employee.id})
        leave = self._payroll_leave('AT_EP', date(2026, 11, 13), date(2026, 11, 17),  # viernes a martes
                                    hse_incident_id=inc.id)
        self.assertEqual(leave.leave_type_id.hse_absence_class, 'work_accident')
        self.assertEqual(inc.hse_leave_days, 5)
        leave.state = 'cancel'
        self.assertEqual(inc.hse_leave_days, 0)

    def test_seniority_from_payroll_contracts(self):
        """La antigüedad sale de los contratos de la nómina y se reinicia tras una interrupción."""
        self._payroll_leave('SICKNESS', date(2026, 2, 2), date(2026, 2, 3))
        profile = self.env['hse.sociodemographic.profile'].create({
            'employee_id': self.employee.id, 'year': 2026, 'date': date(2026, 12, 31)})
        self.assertEqual(profile.seniority_years, 1.0)
        self.env.cr.execute("""
            INSERT INTO hr_contract (name, employee_id, company_id, resource_calendar_id, schedule_pay, wage,
                                     date_start, date_end, state, active)
            VALUES ('Contrato anterior', %s, %s, %s, 'MONTHLY', 1400000, '2025-01-01', '2025-12-31', 'close', true)
            RETURNING id""", (self.employee.id, self.company.id, self.company.resource_calendar_id.id))
        previous_id = self.env.cr.fetchone()[0]
        self.env.invalidate_all()
        profile._compute_from_employee()
        self.assertEqual(profile.seniority_years, 2.0)
        self.env.cr.execute("UPDATE hr_contract SET date_end = '2025-12-01' WHERE id = %s", (previous_id,))
        self.env.invalidate_all()
        profile._compute_from_employee()
        self.assertEqual(profile.seniority_years, 1.0)

    def test_investigation_report_without_injury(self):
        inc = self.env['safety.incident'].create({'name': 'Sin lesión', 'incident_type': 'near_miss'})
        html = self.env['ir.actions.report']._render_qweb_html(
            'hseq_colombia.report_hse_investigation', inc.ids)[0]
        self.assertIn('Sin lesión', html.decode())

    def test_fatal_requires_more(self):
        inc = self.env['safety.incident'].create({
            'name': 'Caída de altura', 'incident_type': 'fatality', 'hse_employee_id': self.employee.id})
        self.assertEqual(inc.hse_at_severity, 'fatal')
        self.assertTrue(inc.hse_mintrabajo_required)
        self.assertEqual(inc.risk_level, 'extreme')

    # --- Indicadores --------------------------------------------------------
    def test_indicators(self):
        today = fields.Date.today()
        self.env['safety.incident'].create({
            'name': 'AT', 'incident_type': 'lost_time', 'hse_employee_id': self.employee.id,
            'date': fields.Datetime.now() - timedelta(minutes=5), 'hse_manual_days': 3, 'hse_charged_days': 0})
        period = self.env['hse.indicator.period'].create({
            'year': today.year, 'month': str(today.month), 'worker_count': 20, 'scheduled_days': 400})
        period.action_compute()
        self.assertEqual(period.at_count, 1)
        self.assertAlmostEqual(period.frequency, 5.0)   # 1/20*100
        self.assertAlmostEqual(period.severity, 15.0)   # 3/20*100
        self.assertAlmostEqual(period.mortality, 0.0)

    # --- Permisos de alto riesgo -------------------------------------------
    def test_permit_requires_certification_and_medical(self):
        permit = self.env['permit.to.work'].create({
            'work_type': 'height_work', 'exact_location': 'Techo',
            'date_start': fields.Datetime.now(), 'date_end': fields.Datetime.now() + timedelta(hours=4),
            'description': 'Limpieza de canales', 'worker_ids': [(6, 0, self.employee.ids)]})
        permit.checklist_ids.write({'checked': True})
        permit.action_submit()
        with self.assertRaises(UserError) as err:
            permit.action_approve()
        self.assertIn('trabajador autorizado', str(err.exception))
        self.assertIn('concepto médico', str(err.exception))
        Cert = self.env['hse.employee.certification']
        Cert.create({'employee_id': self.employee.id, 'issue_date': fields.Date.today() - timedelta(days=10),
                     'type_id': self.env.ref('hseq_colombia.cert_type_alturas_trabajador').id})
        Cert.create({'employee_id': self.supervisor.id, 'issue_date': fields.Date.today() - timedelta(days=10),
                     'type_id': self.env.ref('hseq_colombia.cert_type_alturas_coordinador').id})
        permit.hse_coordinator_id = self.supervisor
        self.env['hse.medical.exam'].create({
            'employee_id': self.employee.id, 'exam_type': 'periodic', 'concept': 'fit',
            'state': 'done', 'done_date': fields.Date.today()})
        permit.action_approve()
        self.assertEqual(permit.state, 'approved')

    # --- Medicina laboral ----------------------------------------------------
    def test_post_incapacity_exam_from_leave(self):
        start = fields.Date.today() - timedelta(days=12)
        leave = self._payroll_leave('SICKNESS', start, start + timedelta(days=6),
                                    type_vals={'hse_post_exam_min_days': 3})
        self.env['hr.leave']._cron_hse_post_incapacity_exams()
        self.assertTrue(leave.hse_post_exam_id)
        self.assertEqual(leave.hse_post_exam_id.exam_type, 'post_incapacity')
        self.assertEqual(leave.hse_post_exam_id.origin_leave_id, leave)

    def test_medical_confidentiality(self):
        user = self.env['res.users'].create({
            'name': 'SST sin salud', 'login': 'sst_no_medical',
            'group_ids': [(6, 0, [self.env.ref('hseq_colombia.group_safety_manager').id])]})
        with self.assertRaises(AccessError):
            self.env['hse.medical.exam'].with_user(user).search([])

    # --- Convivencia ----------------------------------------------------------
    def test_convivencia_confidential(self):
        committee = self.env['hse.committee'].create({'name': 'CCL', 'committee_type': 'convivencia'})
        self.assertEqual(committee.date_end, committee.date_start.replace(year=committee.date_start.year + 2)
                         - timedelta(days=1))
        complaint = self.env['hse.harassment.complaint'].create({
            'committee_id': committee.id, 'complainant_id': self.employee.id})
        self.assertEqual(complaint.deadline, complaint.filing_date + timedelta(days=65))
        meeting = self.env['hse.committee.meeting'].create({'committee_id': committee.id})
        action = self.env['safety.action'].create({'name': 'Compromiso reservado', 'hse_meeting_id': meeting.id})
        manager = self.env['res.users'].create({
            'name': 'Responsable SST', 'login': 'sst_manager_conv',
            'group_ids': [(6, 0, [self.env.ref('hseq_colombia.group_safety_manager').id])]})
        self.assertNotIn(meeting, self.env['hse.committee.meeting'].with_user(manager).search([]))
        self.assertNotIn(action, self.env['safety.action'].with_user(manager).search([]))
        with self.assertRaises(AccessError):
            self.env['hse.harassment.complaint'].with_user(manager).search([])
        member = self.env['res.users'].create({
            'name': 'Integrante CCL', 'login': 'ccl_member',
            'group_ids': [(6, 0, [self.env.ref('hseq_colombia.group_hse_convivencia').id])]})
        self.assertIn(complaint, self.env['hse.harassment.complaint'].with_user(member).search([]))
        self.assertIn(action, self.env['safety.action'].with_user(member).search([]))

    def test_location_gives_work_center(self):
        site = self.env['safety.location'].create({'name': 'Planta Cota', 'hse_work_center_id': self.center.id})
        area = self.env['safety.location'].create({'name': 'Bodega', 'location_type': 'area', 'parent_id': site.id})
        inc = self.env['safety.incident'].create({'name': 'Derrame', 'incident_type': 'property',
                                                  'location_id': area.id})
        self.assertEqual(inc.hse_work_center_id, self.center)
        self.assertEqual(inc.hse_arl_id, self.arl)

    def test_audit_flow(self):
        dept_prod = self.env['hr.department'].create({'name': 'Producción'})
        dept_adm = self.env['hr.department'].create({'name': 'Administración'})
        auditor = create_employee(self.env, {'name': 'Auditora', 'department_id': dept_prod.id})
        copasst = self.env['hse.committee'].create({'name': 'COPASST', 'committee_type': 'copasst'})
        audit = self.env['hse.audit'].create({'year': 2026, 'auditor_employee_id': auditor.id,
                                              'audited_department_ids': [(6, 0, dept_prod.ids)]})
        self.assertEqual(len(audit.line_ids), 13)
        with self.assertRaises(UserError):
            audit.action_start()  # sin COPASST
        audit.write({'copasst_id': copasst.id, 'auditor_competence': 'Profesional SST con licencia'})
        with self.assertRaises(UserError) as err:
            audit.action_start()  # auditora del área auditada
        self.assertIn('independiente', str(err.exception))
        audit.audited_department_ids = [(6, 0, dept_adm.ids)]
        self.company.hse_responsible_id = auditor
        with self.assertRaises(UserError):
            audit.action_start()  # el responsable del SG-SST no audita su propio trabajo
        self.company.hse_responsible_id = self.supervisor
        audit.action_start()
        with self.assertRaises(UserError):
            audit.action_to_report()  # aspectos sin evaluar
        audit.line_ids.write({'result': 'compliant'})
        audit.line_ids[6].result = 'non_compliant'
        self.assertAlmostEqual(audit.compliance_rate, 12 / 13 * 100)
        audit.finding_ids = [(0, 0, {'finding_type': 'nc_minor', 'name': 'Sin procedimiento de gestión del cambio'}),
                             (0, 0, {'finding_type': 'strength', 'name': 'Buena participación del COPASST'})]
        audit.action_to_report()
        with self.assertRaises(UserError):
            audit.action_close()  # falta informe, comunicación y acciones
        audit.action_generate_actions()
        self.assertEqual(len(audit.action_ids), 1)
        audit.write({'conclusions': '<p>Sistema implementado</p>', 'communication_date': fields.Date.today(),
                     'communicated_user_ids': [(6, 0, self.env.ref('base.user_admin').ids)]})
        audit.action_close()
        self.assertEqual(audit.state, 'closed')
        review = self.env['hse.management.review'].create({'year': 2026, 'chaired_by': 'Gerente'})
        self.assertIn(audit, review.audit_ids)
        self.assertEqual(review.audit_nc_count, 1)
        self.assertEqual(len(review.line_ids), 24)
        with self.assertRaises(UserError):
            review.action_done()
        review.line_ids[0].conclusion = 'Estrategias eficaces'
        review.write({'conclusions': '<p>Se mantiene la política</p>', 'communicated_copasst_date': fields.Date.today(),
                      'communicated_sst_date': fields.Date.today()})
        review.action_done()
        self.assertEqual(review.state, 'done')

    def test_res0312_board(self):
        board = self.env.ref('hseq_colombia.board_res_0312')
        self.assertEqual(len(board.chart_ids), 10)
        today = fields.Date.today()
        period = self.env['hse.indicator.period'].create({'year': today.year, 'month': str(today.month),
                                                          'worker_count': 10, 'scheduled_days': 200})
        self.env['safety.incident'].create({'name': 'AT', 'incident_type': 'lost_time',
                                            'hse_employee_id': self.employee.id, 'hse_manual_days': 2})
        period.action_compute()
        data = self.env.ref('hseq_colombia.chart_frequency').get_chart_data()
        self.assertFalse(data.get('error'))
        self.assertIn(10.0, data['datasets'][0]['data'])
        for chart in board.chart_ids:
            self.assertFalse(chart.get_chart_data().get('error'), chart.name)
        models = dict(self.env['safety.dashboard.chart']._allowed_models())
        self.assertNotIn('hse.medical.exam', models)
        self.assertNotIn('hse.harassment.complaint', models)

    def test_dashboard_extra(self):
        data = self.env['safety.dashboard'].get_dashboard_data()
        keys = [k['key'] for k in data['kpis']]
        self.assertIn('hse_score', keys)
        self.assertIn('hse_report_overdue', keys)
        self.assertIn('hse_audit', keys)

    def test_dashboard_audit_only_sst(self):
        # Una auditoría de Calidad del año no es la auditoría anual del SG-SST
        year = fields.Date.context_today(self.env.user).year
        self.env['hse.audit'].search([('year', '=', year)]).write({'state': 'cancelled'})
        self.env['hse.audit'].create({'management_system': 'quality', 'audit_type': 'internal', 'year': year})
        kpi = next(k for k in self.env['safety.dashboard'].get_dashboard_data()['kpis'] if k['key'] == 'hse_audit')
        self.assertEqual(kpi['tone'], 'danger')
        self.assertIn(('management_system', 'in', ('sst', 'integrated')), kpi['domain'])
