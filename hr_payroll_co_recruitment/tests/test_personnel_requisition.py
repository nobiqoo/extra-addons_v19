# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged

SMMLV = 1_500_000.0


@tagged('post_install', '-at_install')
class TestPersonnelRequisition(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env['hr.personnel.requisition'])
        cls.company = cls.env.company
        cls.company.name = 'Art Home Textil'
        cls.company_gold = cls.env['res.company'].create({'name': 'Gold'})
        for company in cls.company | cls.company_gold:
            cls._set_smmlv(company)

        group_user = 'base.group_user'
        group_approver = 'base.group_user,hr_payroll_co_recruitment.group_requisition_approver'
        cls.user_requester = new_test_user(cls.env, 'req_requester', groups=group_user, name='Solicitante Mercadeo')
        cls.user_other = new_test_user(cls.env, 'req_other', groups=group_user, name='Usuario Otra Área')
        cls.user_hr = new_test_user(cls.env, 'req_hr', groups=group_approver, name='Gerente RH')
        cls.user_approver_1 = new_test_user(cls.env, 'req_app1', groups=group_approver, name='Director Mercadeo')
        cls.user_approver_2 = new_test_user(cls.env, 'req_app2', groups=group_approver, name='Gerente Comercial')
        cls.user_recruiter = new_test_user(
            cls.env, 'req_recruiter', name='Reclutador',
            groups='base.group_user,hr_recruitment.group_hr_recruitment_user')
        cls.user_manager = new_test_user(
            cls.env, 'req_manager', name='Administrador RH',
            groups='base.group_user,hr_payroll_co_recruitment.group_requisition_manager')
        for user in (cls.user_requester, cls.user_other, cls.user_hr, cls.user_manager):
            user.write({'company_ids': [(4, cls.company_gold.id)]})

        (cls.company | cls.company_gold).write({'requisition_recruiter_id': cls.user_recruiter.id})

        Department = cls.env['hr.department']
        cls.dept_commercial = Department.create({'name': 'Comercial'})
        cls.dept_marketing = Department.create({'name': 'Mercadeo', 'parent_id': cls.dept_commercial.id})
        cls.dept_other = Department.create({'name': 'Compras y Logística'})
        cls.employee_manager = cls._create_employee('Director Mercadeo', cls.dept_marketing,
                                                    user=cls.user_approver_1)
        cls.dept_marketing.manager_id = cls.employee_manager
        cls.employee_requester = cls._create_employee('Solicitante Mercadeo', cls.dept_marketing,
                                                      user=cls.user_requester)
        cls.employee_other = cls._create_employee('Usuario Otra Área', cls.dept_other, user=cls.user_other)
        cls.dept_marketing.write({
            'requisition_approval_mode': 'all',
            'requisition_approver_ids': [
                (0, 0, {'user_id': cls.user_approver_1.id, 'sequence': 1}),
                (0, 0, {'user_id': cls.user_approver_2.id, 'sequence': 2}),
            ],
        })

        ContractType = cls.env['hr.contract.type']
        cls.type_indefinite = ContractType.create({'term': 'indefinido', 'type_class': 'reg', 'section': 'com'})
        cls.type_fixed = ContractType.create({'term': 'fijo', 'type_class': 'reg', 'section': 'com'})
        cls.type_work = ContractType.create({'term': 'obra-labor', 'type_class': 'reg', 'section': 'ope'})
        cls.type_apprentice = ContractType.create({'term': 'fijo', 'type_class': 'apr', 'section': 'adm'})
        cls.type_integral = ContractType.create({'term': 'indefinido', 'type_class': 'int', 'section': 'adm'})
        cls.risk = cls.env['hr.contract.risk'].create({'name': '1', 'risk_percentage': 0.522})
        cls.risk_3 = cls.env['hr.contract.risk'].create({'name': '3', 'risk_percentage': 2.436})
        cls.location_office = cls.env['hr.work.location'].create({
            'name': 'Oficina', 'address_id': cls.company.partner_id.id, 'company_id': cls.company.id})
        cls.location_other = cls.env['hr.work.location'].create({
            'name': 'Otra', 'address_id': cls.company.partner_id.id, 'company_id': cls.company.id,
            'requires_detail': True})
        cls.job_sales = cls.env['hr.job'].create({
            'name': 'Asesor comercial',
            'department_id': cls.dept_marketing.id,
            'company_id': cls.company.id,
            'no_of_recruitment': 1,
            'user_id': cls.user_recruiter.id,
            'arl_risk_id': cls.risk_3.id,
        })
        cls.calendar = cls.company.resource_calendar_id
        cls.hired_stage = cls.env['hr.recruitment.stage'].search([('hired_stage', '=', True)], limit=1)

    @classmethod
    def _set_smmlv(cls, company):
        Variable = cls.env['economic.variable']
        variable = Variable.search([('code', '=', 'SMMLV'), ('company_id', '=', company.id)], limit=1)
        if not variable:
            variable = Variable.create({'name': 'SMMLV', 'code': 'SMMLV', 'company_id': company.id})
        variable.variable_line_ids.unlink()
        year = fields.Date.today().year
        cls.env['economic.variable.line'].create([
            {'variable_id': variable.id, 'year': str(y), 'month': '1', 'value': SMMLV}
            for y in (year, year + 1)
        ])

    @classmethod
    def _create_employee(cls, name, department, user=None, company=None):
        partner = user.partner_id if user else cls.env['res.partner'].create({'name': name})
        return cls.env['hr.employee'].create({
            'partner_id': partner.id,
            'department_id': department.id,
            'company_id': (company or cls.company).id,
        })

    def _requisition_vals(self, **vals):
        values = {
            'hiring_type': 'payroll',
            'requested_start_date': self.today + relativedelta(days=15),
            'requisition_reason': 'headcount_increase',
            'reason_detail': 'Aumento de ventas',
            'job_id': self.job_sales.id,
            'contract_type_id': self.type_indefinite.id,
            'wage': SMMLV * 2,
            'work_location_id': self.location_office.id,
            'arl_risk_id': self.risk_3.id,
            'vacancy_qty': 1,
            'hr_approver_id': self.user_hr.id,
        }
        values.update(vals)
        return values

    def _create_requisition(self, user=None, **vals):
        Requisition = self.env['hr.personnel.requisition'].with_user(user or self.user_requester)
        return Requisition.create(self._requisition_vals(**vals))

    def _approve_all(self, requisition):
        requisition.with_user(self.user_hr).action_approve()
        for user in requisition.pending_approver_ids:
            requisition.with_user(user).action_approve()

    def _hire(self, applicant):
        applicant.write({'stage_id': self.hired_stage.id})

    # ------------------------------------------------------------------
    # Registro y validaciones
    # ------------------------------------------------------------------

    def test_01_defaults_and_sequence(self):
        """Criterio 1: datos del solicitante por defecto y consecutivo REQ/año/####."""
        requisition = self._create_requisition()
        self.assertEqual(requisition.requester_employee_id, self.employee_requester)
        self.assertEqual(requisition.department_id, self.dept_marketing)
        self.assertEqual(requisition.manager_id, self.employee_manager)
        self.assertEqual(requisition.company_id, self.company)
        self.assertEqual(requisition.request_date, self.today)
        self.assertEqual(requisition.form_code, 'RH-F-008')
        self.assertEqual(requisition.form_version, '3')
        self.assertTrue(requisition.name.startswith('REQ/%s/' % self.today.year), requisition.name)
        self.assertEqual(requisition.arl_risk_id, self.risk_3, 'Propone la clase de riesgo del cargo')

    def test_02_submit_lists_missing_fields(self):
        """Solo se exigen área, cargo, cantidad y Gerente de RH; lo demás puede ir vacío."""
        requisition = self._create_requisition(job_id=False, hr_approver_id=False)
        with self.assertRaises(UserError) as error:
            requisition.action_submit()
        self.assertIn('Cargo a desempeñar', str(error.exception))
        self.assertIn('Gerente Administrativo y de RH', str(error.exception))
        self.assertEqual(requisition.state, 'draft')

        minimal = self.env['hr.personnel.requisition'].with_user(self.user_requester).create({
            'job_id': self.job_sales.id,
            'hr_approver_id': self.user_hr.id,
            'contract_type_id': self.type_work.id,
            'arl_risk_id': False,
        })
        self.assertFalse(minimal.requisition_reason)
        minimal.action_submit()
        self.assertEqual(minimal.state, 'to_approve_hr',
                         'Sin salario, motivo, fechas, lugar, tiempo de servicio ni descripción se puede enviar')

    def test_03_fees_contract_type(self):
        """Criterio 3 / RN-01: con Honorarios no aplica un tipo de contrato de nómina."""
        requisition = self._create_requisition(
            hiring_type='fees', service_duration=3,
            work_description='<p>Diseño de catálogo</p>', wage=SMMLV * 0.5)
        with self.assertRaisesRegex(UserError, 'no corresponde al tipo de contratación'):
            requisition.action_submit()
        requisition.contract_type_id = False
        self.assertTrue(requisition.requires_duration)
        self.assertTrue(requisition.requires_work_description)
        requisition.action_submit()
        self.assertEqual(requisition.state, 'to_approve_hr', 'Honorarios no se valida contra el SMMLV')

    def test_04_minimum_and_integral_wage(self):
        """Criterios 4 y 20: salario mínimo y salario integral (13 SMMLV)."""
        requisition = self._create_requisition(wage=SMMLV - 1)
        with self.assertRaisesRegex(UserError, 'SMMLV'):
            requisition.action_submit()
        requisition.write({'contract_type_id': self.type_integral.id, 'wage': SMMLV * 10})
        self.assertTrue(requisition.is_integral)
        with self.assertRaisesRegex(UserError, 'integral no puede ser inferior a 13 SMMLV'):
            requisition.action_submit()
        requisition.wage = SMMLV * 13
        requisition.action_submit()
        self.assertEqual(requisition.state, 'to_approve_hr')

    def test_05_reason_and_location_rules(self):
        """RN-17 y RN-18 se aplican con datos; el resto de campos ya no es obligatorio."""
        requisition = self._create_requisition(requisition_reason='replacement', vacancy_qty=2)
        with self.assertRaisesRegex(UserError, 'una sola persona'):
            requisition.action_submit()
        requisition.write({'requisition_reason': 'new_position', 'reason_detail': 'Nueva línea'})
        self.assertTrue(requisition.is_new_job)
        with self.assertRaisesRegex(UserError, 'Nombre del cargo nuevo'):
            requisition.action_submit()
        with self.assertRaises(ValidationError):
            requisition.write({'vacancy_qty': 0})
        requisition.write({'requisition_reason': 'headcount_increase', 'vacancy_qty': 1,
                           'work_location_id': self.location_other.id, 'requested_start_date': False})
        requisition.action_submit()
        self.assertEqual(requisition.state, 'to_approve_hr', 'Sin detalle del lugar ni fecha también se envía')

    def test_06_apprentice_not_validated_against_smmlv(self):
        """Criterio 18: el aprendiz no se valida contra el SMMLV completo; la etapa es opcional al enviar."""
        requisition = self._create_requisition(
            contract_type_id=self.type_apprentice.id, wage=SMMLV * 0.75, service_duration=6)
        self.assertTrue(requisition.is_apprenticeship)
        requisition.action_submit()
        self.assertEqual(requisition.state, 'to_approve_hr')

    # ------------------------------------------------------------------
    # Aprobaciones y vacante
    # ------------------------------------------------------------------

    def test_10_flow_existing_job_mode_all(self):
        """Criterios 5, 8 y 17: RH, dos aprobadores en modo Todos y vacante sobre cargo existente."""
        requisition = self._create_requisition(vacancy_qty=2)
        requisition.action_submit()
        self.assertEqual(requisition.state, 'to_approve_hr')
        self.assertEqual(requisition.final_approver_ids, self.user_approver_1 | self.user_approver_2)
        hr_activity = requisition.activity_ids.filtered(lambda a: a.user_id == self.user_hr)
        self.assertTrue(hr_activity, 'El Gerente de RH recibe la actividad')
        self.assertFalse(requisition.with_user(self.user_approver_1).can_approve)

        requisition.with_user(self.user_hr).action_approve()
        self.assertEqual(requisition.state, 'to_approve_final')
        hr_line = requisition.approval_ids.filtered(lambda line: line.level == 'hr')
        self.assertEqual(hr_line.decision, 'approved')
        self.assertEqual(hr_line.approver_name, self.user_hr.name)
        self.assertEqual(set(requisition.activity_ids.user_id.ids),
                         {self.user_approver_1.id, self.user_approver_2.id})

        requisition.with_user(self.user_approver_1).action_approve()
        self.assertEqual(requisition.state, 'to_approve_final', 'Modo Todos espera al segundo aprobador')
        self.assertEqual(requisition.activity_ids.user_id, self.user_approver_2)

        requisition.with_user(self.user_approver_2).action_approve()
        self.assertEqual(requisition.state, 'recruiting')
        self.assertEqual(requisition.recruitment_job_id, self.job_sales)
        self.assertEqual(self.job_sales.no_of_recruitment, 3)
        self.assertNotIn(requisition.name, str(self.job_sales.description or ''), 'El Resumen del puesto no se toca')
        note = self.job_sales.message_ids.filtered(lambda m: requisition.name in str(m.body))[:1]
        self.assertTrue(note, 'Los datos de la requisición quedan como nota del puesto')
        self.assertTrue(note.subtype_id == self.env.ref('mail.mt_note'), 'Es una nota interna')
        self.assertIn('Tipo de contrato', str(note.body))
        self.assertNotIn(str(int(SMMLV * 2)), str(note.body), 'El salario no se publica')
        self.assertEqual(len(requisition._get_report_approvals()), 4)

    def test_11_mode_any_and_sequence(self):
        """RN-19: modo Cualquiera genera con el primero; En orden activa uno tras otro."""
        self.dept_marketing.requisition_approval_mode = 'any'
        requisition = self._create_requisition()
        requisition.action_submit()
        requisition.with_user(self.user_hr).action_approve()
        requisition.with_user(self.user_approver_2).action_approve()
        self.assertEqual(requisition.state, 'recruiting')
        self.assertFalse(requisition.activity_ids.filtered(
            lambda a: a.activity_type_id.res_model == 'hr.personnel.requisition'))

        self.dept_marketing.requisition_approval_mode = 'sequence'
        requisition = self._create_requisition()
        requisition.action_submit()
        requisition.with_user(self.user_hr).action_approve()
        self.assertEqual(requisition.pending_approver_ids, self.user_approver_1)
        with self.assertRaises(UserError):
            requisition.with_user(self.user_approver_2).action_approve()
        requisition.with_user(self.user_approver_1).action_approve()
        self.assertEqual(requisition.pending_approver_ids, self.user_approver_2)
        requisition.with_user(self.user_approver_2).action_approve()
        self.assertEqual(requisition.state, 'recruiting')

    def test_12_approver_resolution_fallbacks(self):
        """Criterio 17: sin aprobadores se usa el área padre y luego el responsable del área."""
        self.dept_commercial.requisition_approver_ids = [(0, 0, {'user_id': self.user_approver_2.id})]
        self.dept_marketing.requisition_approver_ids.unlink()
        requisition = self._create_requisition()
        requisition.action_submit()
        self.assertEqual(requisition.final_approver_ids, self.user_approver_2, 'Toma el área padre')

        self.dept_commercial.requisition_approver_ids.unlink()
        requisition = self._create_requisition()
        requisition.action_submit()
        self.assertEqual(requisition.final_approver_ids, self.user_approver_1, 'Toma el responsable del área')

        self.dept_marketing.manager_id = self.employee_requester
        requisition = self._create_requisition()
        with self.assertRaisesRegex(UserError, 'No hay aprobadores'):
            requisition.action_submit()

    def test_13_self_approval_blocked(self):
        """RN-11 / RN-25: nadie aprueba su propia requisición."""
        requisition = self._create_requisition(user=self.user_hr, requester_employee_id=self.employee_requester.id)
        requisition.action_submit()
        with self.assertRaisesRegex(UserError, 'No es aprobador'):
            requisition.with_user(self.user_hr).action_approve()
        requisition.with_user(self.user_manager).action_approve()
        self.assertEqual(requisition.state, 'to_approve_final')
        with self.assertRaisesRegex(UserError, 'que usted solicitó'):
            requisition.with_user(self.user_requester).action_approve()

    def test_14_return_and_reject(self):
        """Criterios 6 y 7: devolución a Borrador editable y rechazo definitivo."""
        requisition = self._create_requisition()
        requisition.action_submit()
        wizard = self.env['hr.requisition.reject.wizard'].with_user(self.user_hr).create({
            'requisition_id': requisition.id, 'action': 'return', 'reason': 'Ajustar salario'})
        wizard.action_confirm()
        self.assertEqual(requisition.state, 'draft')
        self.assertEqual(requisition.reject_reason, 'Ajustar salario')
        requisition.wage = SMMLV * 3
        requisition.action_submit()
        self.assertEqual(len(requisition.approval_ids.filtered(lambda l: l.decision == 'submitted')), 2)

        wizard = self.env['hr.requisition.reject.wizard'].with_user(self.user_hr).create({
            'requisition_id': requisition.id, 'action': 'reject', 'reason': 'Sin presupuesto'})
        wizard.action_confirm()
        self.assertEqual(requisition.state, 'rejected')
        with self.assertRaises(AccessError):
            requisition.wage = SMMLV * 4
        with self.assertRaises(UserError):
            requisition.with_user(self.user_hr).action_approve()

    def test_15_new_job_and_candidate_name(self):
        """Criterio 9 y nombre del aspirante: se toma de los candidatos (primero los contratados)."""
        requisition = self._create_requisition(
            requisition_reason='new_position', job_id=False, new_job_name='Analista de importaciones',
            vacancy_qty=2)
        requisition.action_submit()
        self._approve_all(requisition)
        job = requisition.sudo().recruitment_job_id
        self.assertEqual(job.name, 'Analista de importaciones')
        self.assertEqual(job.department_id, self.dept_marketing)
        self.assertEqual(job.company_id, self.company)
        self.assertEqual(job.user_id, self.user_recruiter, 'Toma el reclutador por defecto')
        self.assertEqual(job.no_of_recruitment, 2)
        self.assertFalse(requisition.sudo().applicant_ids, 'Ya no se crea una postulación nominativa')
        self.assertFalse(requisition.candidate_name)

        ana, luis = self.env['hr.applicant'].create([
            {'partner_name': 'Ana Pérez', 'job_id': job.id},
            {'partner_name': 'Luis Gómez', 'job_id': job.id},
        ])
        requisition.invalidate_recordset(['candidate_name'])
        self.assertEqual(requisition.candidate_name, 'Ana Pérez, Luis Gómez', 'Sin contratados: los postulados')
        self._hire(luis)
        requisition.invalidate_recordset(['candidate_name'])
        self.assertEqual(requisition.candidate_name, 'Luis Gómez', 'Con contratados: solo ellos')

    def test_16_vacancy_error_keeps_final_approval(self):
        """Si no se puede generar la vacante, la aprobación no se registra."""
        self.company.requisition_recruiter_id = False
        requisition = self._create_requisition(
            requisition_reason='new_position', job_id=False, new_job_name='Cargo sin reclutador')
        requisition.action_submit()
        requisition.with_user(self.user_hr).action_approve()
        requisition.with_user(self.user_approver_1).action_approve()
        with self.assertRaisesRegex(UserError, 'reclutador'):
            requisition.with_user(self.user_approver_2).action_approve()

    # ------------------------------------------------------------------
    # Contratación
    # ------------------------------------------------------------------

    def test_20_hire_prefill_and_close(self):
        """Criterios 11 y 12: precarga de empleado y contrato, y cierre al cubrir los cupos."""
        requisition = self._create_requisition(
            vacancy_qty=2, contract_type_id=self.type_fixed.id, service_duration=6,
            service_duration_unit='months', arl_risk_id=self.risk.id)
        requisition.action_submit()
        self._approve_all(requisition)
        applicants = self.env['hr.applicant'].create([
            {'partner_name': 'Candidato Uno', 'job_id': self.job_sales.id},
            {'partner_name': 'Candidato Dos', 'job_id': self.job_sales.id},
        ])
        self.assertEqual(applicants.requisition_id, requisition, 'Heredan la requisición de la vacante')

        start = requisition.requested_start_date
        for index, applicant in enumerate(applicants):
            self._hire(applicant)
            action = applicant.create_employee_from_applicant()
            employee = self.env['hr.employee'].browse(action['res_id'])
            self.assertEqual(employee.requisition_id, requisition)
            self.assertEqual(employee.department_id, self.dept_marketing)
            self.assertEqual(employee.job_id, self.job_sales)
            self.assertEqual(employee.parent_id, self.employee_manager)
            self.assertEqual(employee.work_location_id, self.location_office)
            self.assertTrue(employee.requisition_contract_missing)
            self.assertIn('Contrato', employee.payroll_missing_data)

            employee.partner_id.vat = '10203040%s' % index
            context = employee.action_create_requisition_contract()['context']
            # Igual que el formulario: los valores por defecto llegan en vals
            Contract = self.env['hr.contract'].with_context(**context)
            contract_vals = Contract.default_get(list(Contract._fields))
            contract_vals['resource_calendar_id'] = self.calendar.id
            contract = Contract.create(contract_vals)
            self.assertEqual(contract.requisition_id, requisition)
            self.assertEqual(contract.contract_type_id, self.type_fixed)
            self.assertEqual(contract.wage, SMMLV * 2)
            self.assertEqual(contract.risk_id, self.risk)
            self.assertEqual(contract.date_start, start)
            self.assertEqual(contract.date_end, start + relativedelta(months=6, days=-1))
            if index == 0:
                self.assertEqual(requisition.state, 'recruiting')

        self.assertEqual(requisition.hired_qty, 2)
        self.assertEqual(requisition.state, 'done')
        self.assertEqual(requisition.final_start_date, start)
        self.assertEqual(self.job_sales.no_of_recruitment, 1, 'Odoo descuenta los cupos al contratar')

    def test_21_apprentice_contract_fiscal_type(self):
        """Criterio 18: la etapa del aprendiz pasa al tipo de cotizante del contrato."""
        requisition = self._create_requisition(
            contract_type_id=self.type_apprentice.id, wage=SMMLV, service_duration=12,
            apprentice_stage='productive')
        employee = self.employee_other
        defaults = requisition._prepare_contract_defaults(employee)
        fiscal_type = self.env['hr.fiscal.type'].browse(defaults['default_fiscal_type_id'])
        self.assertEqual(fiscal_type.code, '19')

    def test_22_cancel_releases_vacancies(self):
        """RN-14: cancelar en reclutamiento resta los cupos pendientes."""
        requisition = self._create_requisition(vacancy_qty=2)
        requisition.action_submit()
        self._approve_all(requisition)
        self.assertEqual(self.job_sales.no_of_recruitment, 3)
        with self.assertRaises(UserError):
            requisition.action_cancel()
        requisition.with_user(self.user_manager).action_cancel()
        self.assertEqual(requisition.state, 'cancel')
        self.assertEqual(self.job_sales.no_of_recruitment, 1)

    # ------------------------------------------------------------------
    # Seguridad y multicompañía
    # ------------------------------------------------------------------

    def test_30_security(self):
        """Criterio 13: otra área no ve la requisición; borrar solo en Borrador."""
        requisition = self._create_requisition()
        Requisition = self.env['hr.personnel.requisition']
        self.assertFalse(Requisition.with_user(self.user_other).search([('id', '=', requisition.id)]))
        self.assertTrue(Requisition.with_user(self.user_approver_1).search([('id', '=', requisition.id)]),
                        'El responsable del área la ve')
        self.assertTrue(Requisition.with_user(self.user_manager).search([('id', '=', requisition.id)]))
        self.assertTrue(Requisition.with_user(self.user_recruiter).search([('id', '=', requisition.id)]),
                        'Reclutamiento consulta las requisiciones')
        self.assertEqual(requisition.with_user(self.user_recruiter).contract_count, 0,
                         'El conteo de contratos no exige acceso a hr.contract')
        with self.assertRaises(AccessError):
            requisition.with_user(self.user_recruiter).write({'vacancy_qty': 2})
        requisition.action_submit()
        with self.assertRaises(AccessError):
            requisition.with_user(self.user_requester).write({'vacancy_qty': 3})
        with self.assertRaises(UserError):
            requisition.unlink()

    def test_31_multicompany(self):
        """Requisición en Gold: consecutivo y SMMLV de su compañía, aprobadores del área de Gold."""
        dept_gold = self.env['hr.department'].create({'name': 'Producción', 'company_id': self.company_gold.id})
        employee_gold = self._create_employee('Solicitante Gold', dept_gold, company=self.company_gold,
                                              user=new_test_user(self.env, 'req_gold', groups='base.group_user'))
        job_gold = self.env['hr.job'].create({'name': 'Operario', 'company_id': self.company_gold.id,
                                              'user_id': self.user_recruiter.id})
        type_gold = self.env['hr.contract.type'].create({
            'term': 'indefinido', 'type_class': 'reg', 'section': 'pro', 'company_id': self.company_gold.id})
        location_gold = self.env['hr.work.location'].create({
            'name': 'Bodega', 'address_id': self.company_gold.partner_id.id, 'company_id': self.company_gold.id})
        requisition = self.env['hr.personnel.requisition'].with_user(self.user_manager).with_company(
            self.company_gold).create(self._requisition_vals(
                company_id=self.company_gold.id, requester_employee_id=employee_gold.id,
                department_id=dept_gold.id, manager_id=False, job_id=job_gold.id,
                contract_type_id=type_gold.id, work_location_id=location_gold.id,
                arl_risk_id=self.risk.id))
        self.assertTrue(requisition.name.startswith('REQ/'))
        dept_gold.requisition_approver_ids = [(0, 0, {'user_id': self.user_manager.id})]
        requisition.action_submit()
        self.assertEqual(requisition.final_approver_ids, self.user_manager)

    def test_32_new_department_approver_line(self):
        """Agregar una línea de aprobador en el formulario (aún sin usuario) no falla."""
        line = self.env['hr.requisition.department.approver'].new({'department_id': self.dept_marketing.id})
        self.assertEqual(line.job_title, '')
        line.user_id = self.user_approver_1
        self.assertEqual(line.job_title, self.employee_manager.job_title or self.employee_manager.job_id.name or '')

    def test_33_applicant_contact_already_employee(self):
        """Si el contacto del candidato ya es de un empleado, se crea un contacto nuevo y el empleado."""
        requisition = self._create_requisition()
        requisition.action_submit()
        self._approve_all(requisition)
        existing_partner = self.employee_requester.partner_id
        applicant = self.env['hr.applicant'].create({
            'partner_name': 'Candidato con correo repetido',
            'job_id': self.job_sales.id,
            'partner_id': existing_partner.id,
        })
        self._hire(applicant)
        action = applicant.create_employee_from_applicant()
        employee = self.env['hr.employee'].browse(action['res_id'])
        self.assertNotEqual(employee.partner_id, existing_partner)
        self.assertEqual(applicant.partner_id, employee.partner_id)
        self.assertEqual(employee.partner_id.name, 'Candidato con correo repetido')
        self.assertEqual(self.employee_requester.partner_id, existing_partner, 'El empleado existente no cambia')

    # ------------------------------------------------------------------
    # Ajustes de la revisión: etapas y salario propuesto
    # ------------------------------------------------------------------

    def test_40_stages_follow_state(self):
        """Las etapas son configurables y siguen al estado del flujo."""
        Stage = self.env['hr.personnel.requisition.stage']
        requisition = self._create_requisition()
        self.assertEqual(requisition.stage_id, self.env.ref('hr_payroll_co_recruitment.stage_draft'))
        requisition.action_submit()
        self.assertEqual(requisition.stage_id.state, 'to_approve_hr')

        stage_recruiting = self.env.ref('hr_payroll_co_recruitment.stage_recruiting')
        stage_recruiting.name = 'Vacante abierta'
        interviews = Stage.create({'name': 'Entrevistas', 'state': 'recruiting',
                                   'sequence': stage_recruiting.sequence + 5})
        self._approve_all(requisition)
        self.assertEqual(requisition.stage_id.name, 'Vacante abierta', 'Entra a la primera etapa de su estado')

        requisition.with_user(self.user_manager).stage_id = interviews
        self.assertEqual(requisition.stage_id, interviews, 'Se mueve entre etapas del mismo estado')
        self.assertEqual(requisition.state, 'recruiting')
        with self.assertRaisesRegex(UserError, 'no se puede mover'):
            requisition.with_user(self.user_manager).stage_id = self.env.ref(
                'hr_payroll_co_recruitment.stage_done')

        with self.assertRaisesRegex(UserError, 'única del estado'):
            self.env.ref('hr_payroll_co_recruitment.stage_draft').unlink()

    def test_41_applicant_salary_proposed(self):
        """El salario de la requisición se propone en la postulación sin pisar el del reclutador."""
        requisition = self._create_requisition(wage=SMMLV * 2)
        requisition.action_submit()
        self._approve_all(requisition)
        applicant, manual = self.env['hr.applicant'].create([
            {'partner_name': 'Con salario de la requisición', 'job_id': self.job_sales.id},
            {'partner_name': 'Con salario propio', 'job_id': self.job_sales.id, 'salary_proposed': 5_000_000},
        ])
        self.assertEqual(applicant.salary_proposed, SMMLV * 2)
        self.assertEqual(manual.salary_proposed, 5_000_000)

    # ------------------------------------------------------------------
    # Mesa de ayuda (formulario de Encuestas)
    # ------------------------------------------------------------------

    def _survey_question(self, key):
        return self.env.ref('hr_payroll_co_recruitment.survey_requisition_q_%s' % key)

    def _answer_requisition_form(self, document, email, extra=True):
        """Simula a un colaborador sin usuario que diligencia el formulario."""
        survey = self.env.ref('hr_payroll_co_recruitment.survey_personnel_requisition')
        (self._survey_question('department') | self._survey_question('job')).action_load_requisition_options()
        q_department, q_job = self._survey_question('department'), self._survey_question('job')
        user_input = self.env['survey.user_input'].create({'survey_id': survey.id})
        Line = self.env['survey.user_input.line']

        def choice(question, **domain):
            key, value = next(iter(domain.items()))
            return question.suggested_answer_ids.filtered(lambda a: a[key] == value)

        lines = [
            ('name', 'char_box', {'value_char_box': 'Colaborador sin usuario'}),
            ('email', 'char_box', {'value_char_box': email}),
            ('document', 'char_box', {'value_char_box': document}),
            ('department', 'suggestion', {'suggested_answer_id': choice(
                q_department, requisition_res_id=self.dept_marketing.id).id}),
            ('reason', 'suggestion', {'suggested_answer_id': self.env.ref(
                'hr_payroll_co_recruitment.survey_requisition_a_headcount').id}),
            ('job', 'suggestion', {'suggested_answer_id': choice(q_job, requisition_res_id=self.job_sales.id).id}),
            ('qty', 'numerical_box', {'value_numerical_box': 2}),
        ]
        if extra:
            lines.append(('notes', 'text_box', {'value_text_box': 'Requiere equipo de cómputo'}))
        Line.create([dict(values, user_input_id=user_input.id, question_id=self._survey_question(key).id,
                          answer_type=answer_type) for key, answer_type, values in lines])
        user_input._mark_done()
        return user_input.requisition_ids

    def test_50_helpdesk_filing_and_ticket_sync(self):
        """Criterio 22: el formulario crea ticket y requisición; el ticket sigue el estado."""
        self.employee_requester.partner_id.vat = '1020304050'
        requisition = self._answer_requisition_form('1020304050', 'colaborador@example.com')
        self.assertEqual(len(requisition), 1)
        self.assertEqual(requisition.origin, 'helpdesk')
        self.assertEqual(requisition.state, 'draft')
        self.assertEqual(requisition.requester_employee_id, self.employee_requester, 'Identificado por documento')
        self.assertEqual(requisition.department_id, self.dept_marketing)
        self.assertEqual(requisition.job_id, self.job_sales)
        self.assertEqual(requisition.vacancy_qty, 2)
        self.assertEqual(requisition.requisition_reason, 'headcount_increase')
        self.assertEqual(requisition.requester_email, 'colaborador@example.com')
        self.assertIn('Requiere equipo de cómputo', str(requisition.extra_info), 'Sin mapeo: Información adicional')

        ticket = requisition.ticket_id
        team = self.env.ref('hr_payroll_co_recruitment.helpdesk_team_personnel_requisition')
        self.assertEqual(ticket.team_id, team)
        self.assertEqual(ticket.requisition_id, requisition)
        self.assertFalse(ticket.requester_to_verify)
        self.assertEqual(ticket.stage_id, self.env.ref('hr_payroll_co_recruitment.helpdesk_stage_requisition_new'))
        self.assertTrue(ticket.message_ids.filtered(lambda m: requisition.name in str(m.body)), 'Acuse de recibo')

        requisition.with_user(self.user_manager).hr_approver_id = self.user_hr
        with self.assertRaisesRegex(UserError, 'Solo Recursos Humanos'):
            requisition.with_user(self.user_requester).action_submit()
        requisition.with_user(self.user_manager).action_submit()
        self.assertEqual(ticket.stage_id, self.env.ref('hr_payroll_co_recruitment.helpdesk_stage_requisition_approval'))
        submit_line = requisition.approval_ids.filtered(lambda line: line.decision == 'submitted')
        self.assertIn('Mesa de ayuda', submit_line.comment)
        self.assertEqual(submit_line.approver_name, self.employee_requester.name)

        self._approve_all(requisition)
        self.assertEqual(requisition.state, 'recruiting')
        self.assertEqual(ticket.stage_id, self.env.ref('hr_payroll_co_recruitment.helpdesk_stage_requisition_recruiting'))
        self.assertFalse(ticket.message_ids.filtered(lambda m: str(int(SMMLV * 2)) in str(m.body)),
                         'Los mensajes al solicitante no incluyen el salario')

        requisition.with_user(self.user_manager).action_cancel()
        self.assertEqual(ticket.stage_id, self.env.ref('hr_payroll_co_recruitment.helpdesk_stage_requisition_cancelled'))

    def test_51_helpdesk_requester_to_verify(self):
        """RN-24 / RN-26: si no se identifica al solicitante, el ticket queda por verificar y no se envía."""
        requisition = self._answer_requisition_form('999999', 'desconocido@example.com', extra=False)
        self.assertFalse(requisition.requester_employee_id)
        self.assertTrue(requisition.ticket_id.requester_to_verify)
        requisition.with_user(self.user_manager).hr_approver_id = self.user_hr
        with self.assertRaisesRegex(UserError, 'Identifique al empleado solicitante'):
            requisition.with_user(self.user_manager).action_submit()
        requisition.with_user(self.user_manager).requester_employee_id = self.employee_requester
        requisition.with_user(self.user_manager).action_submit()
        self.assertEqual(requisition.state, 'to_approve_hr')

    def test_52_survey_mapping_rules(self):
        """RN-27: campo compatible con la pregunta, una sola vez por encuesta y mapeo mínimo."""
        job_field = self.env['ir.model.fields']._get('hr.personnel.requisition', 'job_id')
        with self.assertRaisesRegex(ValidationError, 'no es compatible'):
            self._survey_question('start_date').requisition_field_id = job_field
        with self.assertRaisesRegex(ValidationError, 'ya está mapeado'):
            self._survey_question('location').requisition_field_id = job_field
        with self.assertRaisesRegex(ValidationError, 'Documento del solicitante'):
            self._survey_question('document').requisition_field_id = False

        question = self._survey_question('department')
        question.action_load_requisition_options()
        self.assertIn(self.dept_marketing.id, question.suggested_answer_ids.mapped('requisition_res_id'))
        count = len(question.suggested_answer_ids)
        question.action_load_requisition_options()
        self.assertEqual(len(question.suggested_answer_ids), count, 'Volver a cargar no duplica opciones')

    # ------------------------------------------------------------------
    # Proyectos
    # ------------------------------------------------------------------

    def test_60_project_stat_button(self):
        """El proyecto muestra y abre sus requisiciones de personal."""
        project = self.env['project.project'].create({'name': 'Obra 1'})
        requisition = self._create_requisition(project_id=project.id)
        self.assertEqual(project.personnel_requisition_count, 1)

        button = next(b for b in project._get_stat_buttons()
                      if b.get('action') == 'action_open_personnel_requisitions')
        self.assertEqual(button['number'], 1)
        action = project.action_open_personnel_requisitions()
        self.assertEqual(self.env['hr.personnel.requisition'].search(action['domain']), requisition)
        self.assertEqual(action['context']['default_project_id'], project.id)

    # ------------------------------------------------------------------
    # Distribución, envío masivo y tipos de bono (T14272)
    # ------------------------------------------------------------------

    def test_60_distributed_state(self):
        """Al crear hijas la requisición pasa a Distribuida; sin hijas vuelve a Borrador."""
        parent = self._create_requisition(vacancy_qty=4)
        children = parent._split([1, 1])
        self.assertEqual(parent.state, 'distributed')
        self.assertEqual(parent.stage_id, self.env.ref('hr_payroll_co_recruitment.stage_distributed'))
        with self.assertRaisesRegex(UserError, 'se distribuyó en requisiciones hijas'):
            parent.action_submit()
        with self.assertRaises(AccessError):
            parent.with_user(self.user_requester).reason_detail = 'Cambio'

        children |= parent.with_user(self.user_requester)._split([2])
        self.assertEqual(parent.child_vacancy_qty, 4, 'Distribuye el saldo estando Distribuida')
        self.assertEqual(parent.state, 'distributed')

        children[:1].with_user(self.user_requester).unlink()
        self.assertEqual(parent.state, 'distributed')
        (children - children[:1]).with_user(self.user_requester).unlink()
        self.assertEqual(parent.state, 'draft')

        parent._split([1])
        parent.with_user(self.user_requester).action_cancel()
        self.assertEqual(parent.state, 'cancel')
        parent.with_user(self.user_manager).action_draft()
        self.assertEqual(parent.state, 'distributed', 'Con hijas vuelve a Distribuida')

    def test_64_place_distributed_stage(self):
        """La etapa Distribuida queda después de Borrador aunque el cliente haya reordenado las etapas."""
        Stage = self.env['hr.personnel.requisition.stage']
        for sequence, stage in enumerate(Stage.search([('state', '!=', 'distributed')], order='sequence, id')):
            stage.sequence = sequence
        self.env['ir.config_parameter'].sudo().set_param('hr_payroll_co_recruitment.distributed_stage_placed', False)
        Stage._place_distributed_stage()
        states = Stage.search([], order='sequence, id').mapped('state')
        self.assertEqual(states[states.index('draft') + 1], 'distributed')

    def test_61_migrate_distributed_state(self):
        parent = self._create_requisition(vacancy_qty=2)
        parent._split([1, 1])
        parent.sudo().write({'state': 'draft'})
        self.env['hr.personnel.requisition']._migrate_distributed_state()
        self.assertEqual(parent.state, 'distributed')

    def test_62_mass_submit(self):
        """El envío masivo envía las válidas y explica por qué no se enviaron las demás."""
        parent = self._create_requisition(vacancy_qty=3)
        children = parent._split([1, 1, 1])
        children[2].sudo().hr_approver_id = False
        children[1].with_user(self.user_requester).action_submit()

        records = (children | parent).with_user(self.user_requester)
        wizard = self.env['hr.requisition.submit.wizard'].with_user(self.user_requester).with_context(
            active_model='hr.personnel.requisition', active_ids=records.ids).create({})
        self.assertEqual(wizard.requisition_count, 4)
        self.assertEqual(wizard.draft_count, 2)
        wizard.action_submit()

        self.assertEqual(children[0].state, 'to_approve_hr')
        self.assertEqual(children[2].state, 'draft')
        self.assertEqual(wizard.sent_count, 1)
        self.assertEqual(wizard.failed_count, 3)
        self.assertIn('Gerente Administrativo y de RH', wizard.result)
        self.assertIn('Aprobación RH', wizard.result)
        self.assertIn('se distribuyó en requisiciones hijas', wizard.result)

    def test_63_allowance_type(self):
        """El tipo de bono o auxilio sale del catálogo y se copia a las hijas."""
        Allowance = self.env['hr.personnel.requisition.allowance']
        transport = Allowance.create({'name': 'Auxilio de rodamiento'})
        Allowance.create({'name': 'Bono antiguo', 'active': False})
        self.assertNotIn('Bono antiguo', Allowance.search([]).mapped('name'))

        parent = self._create_requisition(vacancy_qty=2, allowance_type_id=transport.id, allowance=200_000)
        children = parent._split([1, 1])
        self.assertEqual(children.allowance_type_id, transport)
        self.assertEqual(children.sudo().mapped('allowance'), [200_000, 200_000])
