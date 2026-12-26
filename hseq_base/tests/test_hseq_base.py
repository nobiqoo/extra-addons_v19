from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install')
class TestHseqBase(TransactionCase):

    def _employee(self, **vals):
        # La nómina propia (hr_payroll_co) exige contacto en el empleado
        if 'partner_id' in self.env['hr.employee']._fields and not vals.get('user_id'):
            vals['partner_id'] = self.env['res.partner'].create({'name': vals['name']}).id
        return self.env['hr.employee'].create(vals)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Las reglas que tenga la base no deben interferir con las pruebas
        cls.env['hseq.rule'].search([]).active = False
        cls.env['hseq.holiday']._generate_colombia_holidays([2026])
        cls.company = cls.env.company
        cls.manager = new_test_user(cls.env, login='hseq_mgr_base', groups='hseq_base.group_hseq_manager')
        cls.user = new_test_user(cls.env, login='hseq_user_base', groups='hseq_base.group_hseq_user')
        cls.arl_a = cls.env['hseq.arl'].create({'partner_id': cls.env['res.partner'].create({'name': 'ARL A'}).id})
        cls.arl_b = cls.env['hseq.arl'].create({'partner_id': cls.env['res.partner'].create({'name': 'ARL B'}).id})

    def test_company_arl_history(self):
        self.company = self.env['res.company'].create({'name': 'Compañía ARL'})
        CompanyArl = self.env['hseq.company.arl']
        CompanyArl.create({'company_id': self.company.id, 'arl_id': self.arl_a.id,
                           'date_from': date(2024, 1, 1), 'date_to': date(2026, 6, 30)})
        CompanyArl.create({'company_id': self.company.id, 'arl_id': self.arl_b.id,
                           'date_from': date(2026, 7, 1)})
        self.assertEqual(self.company._hseq_get_arl(date(2025, 3, 1)), self.arl_a)
        self.assertEqual(self.company._hseq_get_arl(date(2026, 7, 1)), self.arl_b)
        self.assertFalse(self.company._hseq_get_arl(date(2023, 12, 31)))
        with self.assertRaises(ValidationError):
            CompanyArl.create({'company_id': self.company.id, 'arl_id': self.arl_a.id,
                               'date_from': date(2026, 6, 1), 'date_to': date(2026, 8, 1)})

    def test_norm_derogation_notifies(self):
        norm = self.env.ref('hseq_base.norm_res_2013_1986')
        requirement = self.env['hseq.legal.requirement'].create({
            'norm_id': norm.id, 'article': 'art. 2',
            'requirement': 'Conformar el COPASST', 'responsible_id': self.user.id,
        })
        norm.write({'state': 'derogated'})
        activity = requirement.activity_ids
        self.assertEqual(len(activity), 1)
        self.assertEqual(activity.user_id, self.user)
        # Escribir de nuevo el mismo estado no duplica avisos
        norm.write({'state': 'derogated'})
        self.assertEqual(len(requirement.activity_ids), 1)

    def test_requirement_creates_action(self):
        requirement = self.env['hseq.legal.requirement'].create({
            'norm_id': self.env.ref('hseq_base.norm_res_0312_2019').id,
            'requirement': 'Autoevaluación anual', 'compliance': 'non_compliant',
            'responsible_id': self.user.id, 'evaluation_date': date(2026, 1, 15),
        })
        self.assertEqual(requirement.next_evaluation_date, date(2027, 1, 15))
        context = requirement.action_create_action()['context']
        action = self.env['hseq.action'].with_context(context).create({'date_original': date(2026, 3, 1)})
        self.assertEqual(action.res_model, 'hseq.legal.requirement')
        self.assertEqual(action.res_id, requirement.id)
        self.assertEqual(action.origin_name, requirement.display_name)
        self.assertEqual(requirement.action_count, 1)

    def test_rule_deadline_and_escalation(self):
        """Regla de 2 días hábiles sobre la fecha original de la acción, con escalamiento."""
        employee_mgr = self.env['hr.employee'].create({'name': 'Jefe', 'user_id': self.manager.id})
        self.env['hr.employee'].create({'name': 'Responsable', 'user_id': self.user.id,
                                        'parent_id': employee_mgr.id})
        action = self.env['hseq.action'].create({
            'name': 'Acción de prueba', 'responsible_id': self.user.id,
            'date_original': date(2026, 11, 13),
        })
        action.action_open()
        action.activity_ids.unlink()
        model = self.env['ir.model']._get('hseq.action')
        rule = self.env['hseq.rule'].create({
            'name': 'Plazo de prueba',
            'model_id': model.id,
            'domain': f"[('state', 'in', ('open', 'in_progress')), ('id', '=', {action.id})]",
            'date_field_id': self.env['ir.model.fields']._get('hseq.action', 'date_original').id,
            'days': 2,
            'day_type': 'business',
            'user_field_id': self.env['ir.model.fields']._get('hseq.action', 'responsible_id').id,
            'escalation_days': 1,
            'summary': 'Vence el plazo',
        })
        # Vence el 18 (el 16 es festivo). El 17 todavía no avisa
        rule._evaluate_deadline(today=date(2026, 11, 17))
        self.assertFalse(action.activity_ids)
        rule._evaluate_deadline(today=date(2026, 11, 18))
        self.assertEqual(action.activity_ids.user_id, self.user)
        self.assertEqual(action.activity_ids.date_deadline, date(2026, 11, 18))
        # No duplica
        rule._evaluate_deadline(today=date(2026, 11, 18))
        self.assertEqual(len(action.activity_ids), 1)
        # Escala al jefe un día hábil después del vencimiento
        rule._evaluate_deadline(today=date(2026, 11, 19))
        self.assertEqual(len(action.activity_ids), 2)
        self.assertIn(self.manager, action.activity_ids.user_id)
        self.assertTrue(rule.log_ids.escalated)

    def test_rule_invalid_domain(self):
        with self.assertRaises(ValidationError):
            self.env['hseq.rule'].create({
                'name': 'Mala', 'rule_type': 'block', 'event_code': 'x',
                'model_id': self.env['ir.model']._get('hseq.action').id,
                'domain': "[('campo_que_no_existe', '=', 1)]",
            })

    def test_rule_block(self):
        self.env['hseq.rule'].create({
            'name': 'No abrir sin verificador', 'rule_type': 'block',
            'event_code': 'hseq.action.open',
            'model_id': self.env['ir.model']._get('hseq.action').id,
            'domain': "[('verifier_id', '=', False)]",
            'block_message': 'Asigne verificador',
        })
        action = self.env['hseq.action'].create({
            'name': 'Sin verificador', 'responsible_id': self.user.id, 'date_original': date(2026, 12, 1)})
        with self.assertRaisesRegex(UserError, 'Asigne verificador'):
            self.env['hseq.rule']._hseq_check_blocks(action, 'hseq.action.open')
        # Las acciones consultan el evento al abrirse
        with self.assertRaisesRegex(UserError, 'Asigne verificador'):
            action.action_open()
        self.assertEqual(action.state, 'draft')
        action.verifier_id = self.manager
        self.env['hseq.rule']._hseq_check_blocks(action, 'hseq.action.open')
        action.action_open()
        self.assertEqual(action.state, 'open')

    def test_employee_risk_class(self):
        class_v = self.env.ref('hseq_base.risk_class_5')
        class_i = self.env.ref('hseq_base.risk_class_1')
        center = self.env['hseq.work.center'].create({'name': 'Obra', 'risk_class_id': class_v.id})
        job = self.env['hr.job'].create({'name': 'Auxiliar contable', 'hseq_risk_class_id': class_i.id})
        employee = self._employee(name='Ana', hseq_work_center_id=center.id)
        self.assertEqual(employee.hseq_risk_class_id, class_v)
        employee.job_id = job
        self.assertEqual(employee.hseq_risk_class_id, class_i)

    def test_payroll_adapter(self):
        Adapter = self.env['hseq.payroll.adapter']
        company = self.env['res.company'].create({'name': 'Compañía HSEQ'})
        self._employee(name='Luis', company_id=company.id)
        self.assertEqual(Adapter.get_headcount(company, date(2026, 1, 1), date.today()), 1)
        self.assertGreater(Adapter.get_hours_worked(company, date(2026, 11, 2), date(2026, 11, 6)), 0)
        # Las ausencias las entrega cada puente de nómina; el núcleo no las lee
        self.assertEqual(Adapter.get_absences(company, date(2026, 11, 1), date(2026, 11, 30)), [])
