# -*- coding: utf-8 -*-
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestHrPilaPayment(TransactionCase):
    """ Consolidación y pago de la PILA con un egreso de account_voucher.

    Planilla de noviembre con dos empleados:
    - Empleado 1 (IBC 1.000.000): se le descontó de más en salud (46.000 de 40.000).
    - Empleado 2 (IBC 2.000.000 en planilla, nómina sobre 1.800.000): aumento
      retroactivo; la planilla le cobra 8.000 más en salud y 8.000 en pensión.
    - ARL causada 50 pesos por debajo de la planilla (redondeo).
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids |= (
            cls.env.ref('hr_payroll_co.group_pila_payment_payer')
            | cls.env.ref('hr_payroll_co.manager_payslip'))
        cls.company = cls.env.company
        icp = cls.env['ir.config_parameter'].sudo()
        icp.set_param('hr_payroll_co.eps_rate_employee', 4)
        icp.set_param('hr_payroll_co.eps_rate_employer', 8.5)
        icp.set_param('hr_payroll_co.pen_rate_employee', 4)
        icp.set_param('hr_payroll_co.pen_rate_employer', 12)

        Account = cls.env['account.account']

        def account(code, name, account_type, reconcile=False):
            return Account.create({
                'code': code, 'name': name, 'account_type': account_type,
                'reconcile': reconcile})

        cls.acc_eps = account('237005', 'Aportes EPS', 'liability_current', True)
        cls.acc_arl = account('237006', 'Aportes ARL', 'liability_current', True)
        cls.acc_para = account('237010', 'Aportes parafiscales', 'liability_current', True)
        cls.acc_pens = account('238030', 'Fondos de pensiones', 'liability_current', True)
        cls.acc_expense = account('510568', 'Aportes', 'expense')
        cls.acc_round_exp = account('530595', 'Ajuste al peso gasto', 'expense')
        cls.acc_round_inc = account('429581', 'Ajuste al peso ingreso', 'income_other')
        cls.acc_higher = account('510599', 'Mayor valor aportes', 'expense')
        cls.acc_interest = account('530520', 'Intereses de mora', 'expense')
        cls.acc_receivable = account('136595', 'CxC empleados', 'asset_current', True)
        cls.acc_payable = account('250595', 'CxP empleados', 'liability_current', True)

        cls.bank_journal = cls.env['account.journal'].create({
            'name': 'Banco PILA', 'code': 'BPIL', 'type': 'bank'})
        cls.misc_journal = cls.env['account.journal'].create({
            'name': 'Nómina', 'code': 'NOMP', 'type': 'general'})

        Partner = cls.env['res.partner']
        cls.eps = Partner.create({'name': 'EPS Sura', 'is_company': True})
        cls.afp = Partner.create({'name': 'Porvenir', 'is_company': True})
        cls.arl = Partner.create({'name': 'ARL Positiva', 'is_company': True})
        cls.ccf = Partner.create({'name': 'Comfama', 'is_company': True})
        cls.sena = Partner.create({'name': 'SENA', 'is_company': True})
        cls.icbf = Partner.create({'name': 'ICBF', 'is_company': True})
        cls.operator = Partner.create({'name': 'Aportes en Línea', 'is_company': True})

        concepts = cls.env['hr.concept'].search([('code', 'in', (
            'AP_EPS', 'AP_PENS', 'AP_ARL', 'AP_CCF', 'AP_SENA', 'AP_ICBF',
            'DED_EPS', 'DED_PENS', 'FOND_SOL', 'FOND_SUB'))])
        partner_types = {
            'AP_EPS': 'EPS', 'DED_EPS': 'EPS', 'AP_PENS': 'PEN', 'DED_PENS': 'PEN',
            'FOND_SOL': 'PEN', 'FOND_SUB': 'PEN', 'AP_ARL': 'ARL', 'AP_CCF': 'CCF',
            'AP_SENA': 'OTHER', 'AP_ICBF': 'OTHER'}
        for concept in concepts:
            concept.partner_type = partner_types[concept.code]
        concepts.filtered(lambda c: c.code == 'AP_SENA').partner_id = cls.sena
        concepts.filtered(lambda c: c.code == 'AP_ICBF').partner_id = cls.icbf
        cls.concepts = {c.code: c for c in concepts}

        cls.company.write({
            'pila_operator_partner_id': cls.operator.id,
            'pila_journal_id': cls.bank_journal.id,
            'pila_rounding_tolerance': 1000,
            'pila_rounding_expense_account_id': cls.acc_round_exp.id,
            'pila_rounding_income_account_id': cls.acc_round_inc.id,
            'pila_higher_value_account_id': cls.acc_higher.id,
            'pila_late_interest_account_id': cls.acc_interest.id,
            'pila_employee_min_amount': 5000,
            'pila_employee_receivable_account_id': cls.acc_receivable.id,
            'pila_employee_payable_account_id': cls.acc_payable.id,
        })
        NoveltyType = cls.env['hr.novelty.type']
        cls.company.pila_deduction_novelty_type_id = NoveltyType.create({
            'name': 'Ajuste aportes PILA', 'code': 'PILA_DED', 'category': 'deductions'})
        cls.company.pila_refund_novelty_type_id = NoveltyType.create({
            'name': 'Devolución aportes PILA', 'code': 'PILA_DEV', 'category': 'non_taxed_earnings'})

        Map = cls.env['hr.pila.account.map']
        for subsystem, accounts in (('salud', cls.acc_eps | cls.acc_para),
                                    ('pension', cls.acc_pens), ('arl', cls.acc_arl),
                                    ('ccf', cls.acc_para), ('sena', cls.acc_para),
                                    ('icbf', cls.acc_para)):
            Map.create({'subsystem': subsystem, 'account_ids': [(6, 0, accounts.ids)]})

        cls.period = cls.env['hr.period'].create({
            'name': 'Noviembre 2026', 'start': date(2026, 11, 1), 'end': date(2026, 11, 30),
            'type_period': 'MONTHLY', 'active': True, 'allow_create': True})
        cls.payslip_type = cls.env['hr.payslip.type'].search([], limit=1) or \
            cls.env['hr.payslip.type'].create({'name': 'Nómina', 'category': 'NOM'})

        cls.contract1 = cls._create_contract('Empleado Uno', '1001')
        cls.contract2 = cls._create_contract('Empleado Dos', '1002')

        # Nóminas causadas: deducciones de salud y pensión
        cls._create_payslip(cls.contract1, eps=46000, pens=40000)
        cls._create_payslip(cls.contract2, eps=72000, pens=72000)

        # Planilla causada
        cls.form = cls.env['hr.contribution.form'].create({
            'period_id': cls.period.id, 'journal_id': cls.misc_journal.id})
        cls._create_form_line(cls.contract1, ibc=1000000, arl=5300, ccf=40000)
        cls._create_form_line(cls.contract2, ibc=2000000, arl=10500, ccf=80000)
        # Aporte empresa como lo causa to_paid: total planilla − descontado (si es positivo)
        cls.form_move = cls._create_move([
            (cls.acc_eps, cls.eps, 80000 - 72000),
            (cls.acc_pens, cls.afp, 160000 - 40000),
            (cls.acc_pens, cls.afp, 320000 - 72000),
            (cls.acc_arl, cls.arl, 5300 + 10450),
            (cls.acc_para, cls.ccf, 40000 + 80000),
        ])
        cls.form.write({'state': 'paid', 'move_id': cls.form_move.id})

    @classmethod
    def _create_contract(cls, name, vat):
        partner = cls.env['res.partner'].create({'name': name, 'vat': vat})
        employee = cls.env['hr.employee'].create({'partner_id': partner.id})
        return cls.env['hr.contract'].create({
            'employee_id': employee.id, 'state': 'open', 'wage': 1000000,
            'resource_calendar_id': cls.company.resource_calendar_id.id,
            'date_start': date(2026, 1, 1),
            'eps_id': cls.eps.id, 'afp_pension_id': cls.afp.id,
            'arl_id': cls.arl.id, 'ccf_id': cls.ccf.id,
        })

    @classmethod
    def _create_move(cls, credits):
        lines = []
        total = 0
        for account, partner, amount in credits:
            lines.append((0, 0, {'account_id': account.id, 'partner_id': partner.id,
                                 'name': partner.name, 'credit': amount}))
            total += amount
        lines.append((0, 0, {'account_id': cls.acc_expense.id, 'name': 'Gasto', 'debit': total}))
        move = cls.env['account.move'].create({
            'journal_id': cls.misc_journal.id, 'date': date(2026, 11, 30),
            'move_type': 'entry', 'line_ids': lines})
        move.action_post()
        return move

    @classmethod
    def _create_payslip(cls, contract, eps, pens):
        move = cls._create_move([(cls.acc_eps, cls.eps, eps), (cls.acc_pens, cls.afp, pens)])
        payslip = cls.env['hr.payslip'].create({
            'contract_id': contract.id, 'employee_id': contract.employee_id.id,
            'period_id': cls.period.id, 'payslip_type_id': cls.payslip_type.id,
            'journal_id': cls.misc_journal.id,
        })
        payslip.write({'state': 'paid', 'move_id': move.id})
        cls.env['hr.payslip.line'].create([
            {'payslip_id': payslip.id, 'name': 'Salud', 'concept_id': cls.concepts['DED_EPS'].id,
             'category': 'deductions', 'total': eps},
            {'payslip_id': payslip.id, 'name': 'Pensión', 'concept_id': cls.concepts['DED_PENS'].id,
             'category': 'deductions', 'total': pens},
        ])
        return payslip

    @classmethod
    def _create_form_line(cls, contract, ibc, arl, ccf):
        cls.env['hr.contribution.form.line'].create({
            'contribution_id': cls.form.id, 'contract_id': contract.id,
            'employee_id': contract.employee_id.id, 'main': True,
            'eps_ibc': ibc, 'eps_rate': 0.04, 'eps_cot': ibc * 0.04,
            'pens_ibc': ibc, 'pens_rate': 0.16, 'pens_cot': ibc * 0.16, 'pens_total': ibc * 0.16,
            'arl_cot': arl, 'ccf_cot': ccf,
        })

    def _consolidate(self):
        action = self.form.action_create_pila_payment()
        return self.env['hr.pila.payment'].browse(action['res_id'])

    def _line(self, payment, subsystem, partner):
        return payment.line_ids.filtered(
            lambda l: l.subsystem == subsystem and l.partner_id == partner)

    def _approve_and_pay(self, payment):
        self.company.pila_allow_self_approval = True
        payment.employee_line_ids.action_approve()
        payment.action_approve()
        payment.action_pay()

    def test_01_consolidation(self):
        payment = self._consolidate()
        self.assertEqual(payment.state, 'consolidated')
        self.assertEqual(self.form.pila_payment_id, payment)
        self.assertEqual(payment.total_form, 120000 + 480000 + 15800 + 120000)

        eps_line = self._line(payment, 'salud', self.eps)
        self.assertEqual(eps_line.employee_amount, 46000 + 72000)
        self.assertEqual(eps_line.company_amount, 8000)
        self.assertEqual(eps_line.form_amount, 120000)
        self.assertEqual(eps_line.difference, -6000)
        self.assertEqual(eps_line.employee_difference, -6000)
        self.assertEqual(eps_line.treatment, 'none')

        arl_line = self._line(payment, 'arl', self.arl)
        self.assertEqual(arl_line.residual_difference, 50)
        self.assertEqual(arl_line.treatment, 'rounding')

        # CCF y parafiscales comparten cuenta; el subsistema sale de la entidad
        self.assertEqual(self._line(payment, 'ccf', self.ccf).liability_amount, 120000)

        emp = payment.employee_line_ids
        emp1_eps = emp.filtered(lambda l: l.contract_id == self.contract1 and l.subsystem == 'salud')
        self.assertEqual(emp1_eps.difference, -6000)
        self.assertEqual(emp1_eps.treatment, 'refund')
        emp2 = emp.filtered(lambda l: l.contract_id == self.contract2)
        self.assertEqual(sorted(emp2.mapped('difference')), [8000, 8000])
        self.assertEqual(set(emp2.mapped('treatment')), {'charge'})
        self.assertEqual(set(emp2.mapped('state')), {'proposed'})

    def test_02_validations(self):
        payment = self._consolidate()
        # PPG-02: la planilla ya tiene un pago activo
        with self.assertRaises(UserError):
            self.form.action_create_pila_payment()
        # PPG-11: quien consolida no aprueba
        with self.assertRaises(UserError):
            payment.action_approve()
        self.company.pila_allow_self_approval = True
        # PPG-05: diferencia fuera de tolerancia sin tratamiento
        self.company.pila_rounding_tolerance = 10
        payment.action_consolidate()
        self.assertEqual(self._line(payment, 'arl', self.arl).treatment, 'pending')
        with self.assertRaises(UserError):
            payment.action_approve()
        arl_line = self._line(payment, 'arl', self.arl)
        arl_line.treatment = 'expense'
        with self.assertRaises(UserError):
            payment.action_approve()  # falta justificación
        arl_line.justification = 'Tarifa ARL ajustada por el operador'
        payment.action_approve()
        # PPG-13: diferencias por empleado sin aprobar
        with self.assertRaises(UserError):
            payment.action_pay()

    def test_03_pay_and_reconcile(self):
        payment = self._consolidate()
        liabilities = payment.line_ids.move_line_ids
        self._approve_and_pay(payment)
        self.assertEqual(payment.state, 'paid')
        voucher = payment.voucher_id
        self.assertEqual(voucher.state, 'posted')
        self.assertEqual(voucher.amount, payment.total_form)
        self.assertEqual(voucher.partner_id, self.operator)
        self.assertTrue(all(liabilities.mapped('reconciled')))
        move = voucher.move_id
        # Cada débito conserva el tercero de su entidad
        for partner, account in ((self.eps, self.acc_eps), (self.afp, self.acc_pens),
                                 (self.arl, self.acc_arl), (self.ccf, self.acc_para)):
            balance = sum(self.env['account.move.line'].search([
                ('account_id', '=', account.id), ('partner_id', '=', partner.id),
                ('parent_state', '=', 'posted')]).mapped('balance'))
            self.assertAlmostEqual(balance, 0, msg=partner.name)
        bank = move.line_ids.filtered(lambda l: l.partner_id == self.operator and l.credit)
        self.assertEqual(len(bank.filtered(lambda l: l.credit == payment.total_form)), 1)
        receivable = move.line_ids.filtered(lambda l: l.account_id == self.acc_receivable)
        self.assertEqual(sum(receivable.mapped('debit')), 16000)
        self.assertEqual(receivable.partner_id, self.contract2.employee_id.partner_id)
        payable = move.line_ids.filtered(lambda l: l.account_id == self.acc_payable)
        self.assertEqual(sum(payable.mapped('credit')), 6000)
        rounding = move.line_ids.filtered(lambda l: l.account_id == self.acc_round_exp)
        self.assertEqual(rounding.debit, 50)
        self.assertFalse(self.env['account.payment'].search([('memo', '=', voucher.name)]))
        # Novedades para la próxima nómina
        novelties = payment.employee_line_ids.input_id
        self.assertEqual(len(novelties), 3)
        self.assertEqual(sorted(novelties.mapped('amount')), [6000, 8000, 8000])
        self.assertEqual(set(novelties.mapped('state')), {'confirm'})

    def test_04_cancel_from_voucher(self):
        payment = self._consolidate()
        liabilities = payment.line_ids.move_line_ids
        self._approve_and_pay(payment)
        novelties = payment.employee_line_ids.input_id
        payment.voucher_id.action_cancel()
        self.assertEqual(payment.state, 'cancel')
        self.assertFalse(any(liabilities.mapped('reconciled')))
        self.assertFalse(self.form.pila_payment_id)
        self.assertEqual(set(novelties.mapped('state')), {'cancel'})
        # La planilla queda disponible para un nuevo pago
        new_payment = self._consolidate()
        self.assertEqual(new_payment.state, 'consolidated')

    def test_05_novelty_applied_reconciles_and_blocks_cancel(self):
        payment = self._consolidate()
        self._approve_and_pay(payment)
        emp_line = payment.employee_line_ids.filtered(
            lambda l: l.contract_id == self.contract2 and l.subsystem == 'salud')
        # Nómina siguiente: la novedad de deducción acredita la cuenta por cobrar
        partner = self.contract2.employee_id.partner_id
        payslip_move = self.env['account.move'].create({
            'journal_id': self.misc_journal.id, 'date': date(2026, 12, 15), 'move_type': 'entry',
            'line_ids': [
                (0, 0, {'account_id': self.acc_receivable.id, 'partner_id': partner.id,
                        'name': 'Ajuste aportes', 'credit': 8000}),
                (0, 0, {'account_id': self.acc_expense.id, 'name': 'Neto', 'debit': 8000}),
            ]})
        payslip_move.action_post()
        emp_line._reconcile_with_payslip(payslip_move)
        self.assertEqual(emp_line.state, 'applied')
        self.assertTrue(emp_line.voucher_move_line_id.reconciled)
        with self.assertRaises(UserError):
            payment.action_cancel()

    def test_06_late_interest(self):
        payment = self._consolidate()
        self.form.pila_due_date = date(2026, 12, 10)
        payment.payment_date = date(2026, 12, 15)
        self.assertTrue(payment.late_payment_warning)
        payment.late_interest = 12000
        self.assertFalse(payment.late_payment_warning)
        self._approve_and_pay(payment)
        self.assertEqual(payment.voucher_id.amount, payment.total_form + 12000)
        interest = payment.voucher_id.move_id.line_ids.filtered(
            lambda l: l.account_id == self.acc_interest)
        self.assertEqual(interest.debit, 12000)

    def test_07_deducted_but_not_in_form(self):
        """ Escenario 3: descuento en nómina de un empleado que no quedó en la planilla """
        contract3 = self._create_contract('Empleado Tres', '1003')
        self._create_payslip(contract3, eps=30000, pens=30000)
        payment = self._consolidate()
        eps_line = self._line(payment, 'salud', self.eps)
        self.assertEqual(eps_line.difference, -6000 - 30000)
        self.assertEqual(eps_line.residual_difference, 0)
        emp3 = payment.employee_line_ids.filtered(lambda l: l.contract_id == contract3)
        self.assertEqual(sorted(emp3.mapped('difference')), [-30000, -30000])
        self.assertEqual(set(emp3.mapped('treatment')), {'refund'})
        self._approve_and_pay(payment)
        payable = payment.voucher_id.move_id.line_ids.filtered(
            lambda l: l.account_id == self.acc_payable
            and l.partner_id == contract3.employee_id.partner_id)
        self.assertEqual(sum(payable.mapped('credit')), 60000)
        self.assertEqual(payment.voucher_id.amount, payment.total_form)

    def test_08_two_forms_one_payment(self):
        """ Escenario 7: planilla de empleados y de corrección en un solo egreso """
        contract3 = self._create_contract('Empleado Tres', '1003')
        self._create_payslip(contract3, eps=20000, pens=20000)
        form2 = self.env['hr.contribution.form'].create({
            'period_id': self.period.id, 'journal_id': self.misc_journal.id})
        self.env['hr.contribution.form.line'].create({
            'contribution_id': form2.id, 'contract_id': contract3.id,
            'employee_id': contract3.employee_id.id, 'main': True,
            'eps_ibc': 500000, 'eps_rate': 0.04, 'eps_cot': 20000,
            'pens_ibc': 500000, 'pens_rate': 0.16, 'pens_cot': 80000, 'pens_total': 80000,
        })
        move2 = self._create_move([(self.acc_pens, self.afp, 60000)])
        form2.write({'state': 'paid', 'move_id': move2.id})
        action = (self.form | form2).action_create_pila_payment()
        payment = self.env['hr.pila.payment'].browse(action['res_id'])
        self.assertEqual(payment.contribution_form_ids, self.form | form2)
        self.assertEqual(self._line(payment, 'pension', self.afp).residual_difference, 0)
        self._approve_and_pay(payment)
        self.assertEqual(len(payment.voucher_id), 1)
        self.assertEqual(payment.voucher_id.amount, 735800 + 100000)
        self.assertEqual(form2.pila_payment_id, payment)
