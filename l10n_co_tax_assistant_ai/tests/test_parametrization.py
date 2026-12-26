# -*- coding: utf-8 -*-
from datetime import date

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.addons.l10n_co_tax_assistant_ai.models.l10n_co_tax_form import evaluate_formula


@tagged('post_install', '-at_install')
class TestTaxAssistantParametrization(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Form = cls.env['l10n_co.tax.form']
        cls.Year = cls.env['l10n_co.tax.year']
        cls.concept_services = cls.env.ref('l10n_co_tax_assistant_ai.concept_wh_services')
        cls.Year.search([('year', '=', 2030)]).unlink()
        cls.Year.create({'year': 2030, 'uvt': 50000})

    def _form(self, **values):
        return self.Form.create({
            'name': 'F350 prueba', 'form_type': 'f350', 'date_from': '2030-01-01',
            'company_id': self.env.company.id, **values,
        })

    # ── Formularios y renglones ───────────────────────────────────────────

    def test_formula_order_and_validation(self):
        form = self._form(line_ids=[
            (0, 0, {'code': 'T', 'name': 'Total', 'compute_method': 'formula', 'formula': 'max([A] - [B], 0)'}),
            (0, 0, {'code': 'A', 'name': 'A', 'compute_method': 'concept_tax', 'concept_ids': self.concept_services.ids}),
            (0, 0, {'code': 'B', 'name': 'B', 'compute_method': 'account', 'account_codes': '2365, -236595'}),
        ])
        self.assertEqual(form.line_ids._get_computation_order().mapped('code'), ['A', 'B', 'T'])
        self.assertEqual(evaluate_formula('max([A] - [B], 0)', {'A': 1000, 'B': 3000}), 0)
        line_a = form.line_ids.filtered(lambda line: line.code == 'A')
        with self.assertRaises(ValidationError):
            line_a.write({'compute_method': 'formula', 'formula': '[T]'})
        with self.assertRaises(ValidationError):
            line_a.write({'compute_method': 'formula', 'formula': '[NO_EXISTE]'})
        with self.assertRaises(ValidationError):
            line_a.write({'compute_method': 'formula', 'formula': '[B] +'})

    def test_rounding_half_up_to_thousand(self):
        form = self._form(line_ids=[(0, 0, {'code': 'A', 'name': 'A', 'compute_method': 'manual'})])
        self.assertEqual([form.line_ids._round(value) for value in (2500, 1499, 1500.4)], [3000, 1000, 2000])

    def test_form_versions(self):
        old = self._form(date_to='2030-12-31')
        new = self._form(name='F350 nueva', date_from='2031-01-01')
        self.assertEqual(self.Form._get_form('f350', date(2030, 6, 1), self.env.company), old)
        self.assertEqual(self.Form._get_form('f350', date(2031, 6, 1), self.env.company), new)
        with self.assertRaises(ValidationError):
            self._form(name='Solapada', date_from='2030-06-01')

    def test_missing_form(self):
        with self.assertRaises(UserError):
            self.Form._get_form('reteica_municipal', date(1990, 1, 1), self.env.company)

    # ── Conceptos, UVT y calendario ───────────────────────────────────────

    def test_concept_rate_by_partner_type(self):
        concept = self.env['l10n_co.tax.concept'].create({
            'name': 'Prueba', 'code': 'test_concept', 'tax_kind': 'withholding',
            'rate_ids': [
                (0, 0, {'date_from': '2030-01-01', 'partner_type': 'company', 'rate': 4, 'base_min_uvt': 2}),
                (0, 0, {'date_from': '2030-01-01', 'partner_type': 'all', 'rate': 6, 'base_min_uvt': 2}),
            ],
        })
        company_partner = self.env['res.partner'].create({'name': 'PJ', 'is_company': True})
        person = self.env['res.partner'].create({'name': 'PN'})
        on = date(2030, 3, 1)
        self.assertEqual(concept._get_rate(on, company_partner).rate, 4)
        self.assertEqual(concept._get_rate(on, person).rate, 6)
        self.assertEqual(concept._get_rate(on, company_partner)._get_base_min(on), 100000)
        with self.assertRaises(ValidationError):
            concept.rate_ids = [(0, 0, {'date_from': '2030-06-01', 'partner_type': 'company', 'rate': 3})]

    def test_min_penalty_and_due_date(self):
        self.assertEqual(self.Year._get_year(2030).min_penalty_amount, 500000)
        Due = self.env['l10n_co.tax.due.date']
        Due.create({'year': 2030, 'form_type': 'f350', 'periodicity': 'monthly', 'period': 1,
                    'digit_from': 0, 'digit_to': 0, 'date_due': '2030-02-24'})
        Due.create({'year': 2030, 'form_type': 'f350', 'periodicity': 'monthly', 'period': 1,
                    'digit_from': 1, 'digit_to': 1, 'date_due': '2030-02-10'})
        self.assertEqual(str(Due._get_due_date('f350', 2030, 'monthly', 1, '900089420')), '2030-02-24')
        self.assertEqual(str(Due._get_due_date('f350', 2030, 'monthly', 1, '800.123.451')), '2030-02-10')
        with self.assertRaises(ValidationError):
            Due.create({'year': 2030, 'form_type': 'f300', 'periodicity': 'bimonthly', 'period': 7, 'date_due': '2030-02-10'})

    # ── Asignar conceptos a impuestos ─────────────────────────────────────

    def test_concept_assign_wizard(self):
        group = self.env['account.tax.group'].create({'name': 'Retenciones', 'country_id': self.env.company.country_id.id})

        def tax(name, amount, use):
            return self.env['account.tax'].create({
                'name': name, 'amount': amount, 'type_tax_use': use, 'tax_group_id': group.id,
                'country_id': self.env.company.country_id.id})

        services = tax('RETENCION X SERVICIOS 4% PERSONA JURIDICA', -4, 'purchase')
        vat_purchase = tax('IVA DESCONTABLE 5%', 5, 'purchase')
        advance = tax('ANTICIPO AUTORRETENCION ESPECIAL RENTA 0.55% DB', -0.55, 'sale')
        wizard = self.env['l10n_co.tax.concept.assign.wizard'].create({})
        wizard.action_apply()
        self.assertEqual(services.l10n_co_tax_concept_id, self.concept_services)
        self.assertEqual(vat_purchase.l10n_co_tax_concept_id.code, 'vat_goods_5')
        self.assertEqual(advance.l10n_co_tax_concept_id.code, 'not_declared',
                         'La contrapartida de la autorretención no va en el formulario')

    def test_concept_assign_wizard_vat_zero(self):
        group = self.env['account.tax.group'].create({'name': 'IVA', 'country_id': self.env.company.country_id.id})

        def tax(name):
            return self.env['account.tax'].create({
                'name': name, 'amount': 0, 'type_tax_use': 'sale', 'tax_group_id': group.id,
                'country_id': self.env.company.country_id.id})

        Wizard = self.env['l10n_co.tax.concept.assign.wizard']
        for name, code in [('IVA Ventas No Gravadas', 'vat_not_taxed'), ('Ingresos no gravados', 'vat_not_taxed'),
                           ('IVA Ventas Excluidas', 'vat_excluded'), ('0% IVA Excluido', 'vat_excluded'),
                           ('IVA Ventas Exentas', 'vat_exempt'), ('IVA Exento', 'vat_exempt')]:
            self.assertEqual(Wizard._suggest_concept(tax(name))[0].code, code, name)
        if 'dian_tax_type_id' in self.env['account.tax']._fields:
            vat_type = self.env['dian.tax.type'].search([('dian_code', '=', '01')], limit=1)
            if vat_type:
                zero = tax('IVA Ventas 0%')
                zero.dian_tax_type_id = vat_type
                self.assertFalse(Wizard._suggest_concept(zero)[0], 'Un IVA de venta del 0 % no es IVA generado')
                zero.amount = 19
                self.assertEqual(Wizard._suggest_concept(zero)[0].code, 'vat_generated_19')

    # ── Datos de fábrica ──────────────────────────────────────────────────

    def test_factory_forms_are_consistent(self):
        f350 = self.env.ref('l10n_co_tax_assistant_ai.form_f350_2024')
        f300 = self.env.ref('l10n_co_tax_assistant_ai.form_f300_2020')
        (f350 | f300)._check_lines()
        codes = f350.line_ids.mapped('code')
        for code in ('29', '42', '79', '95', '130', '131', '134', '135', '137', '138', '148', '155', '980'):
            self.assertIn(code, codes)
        total = f350.line_ids.filtered(lambda line: line.code == '130')
        self.assertIn('[121]', total.formula)
        self.assertTrue(total.formula.endswith('- [129]'))
        order = f300.line_ids._get_computation_order().mapped('code')
        self.assertLess(order.index('42.1'), order.index('42'))
        self.assertLess(order.index('81'), order.index('88'))
        values = {'67': 1000, '81': 300, '84': 900, '85': 100, '87': 0}
        line_88 = f300.line_ids.filtered(lambda line: line.code == '88')
        line_89 = f300.line_ids.filtered(lambda line: line.code == '89')
        self.assertEqual(evaluate_formula(line_88.formula, values), 0)
        self.assertEqual(evaluate_formula(line_89.formula, values), 300, 'Saldo a favor cuando 84 + 85 superan el saldo a pagar')

    def test_factory_rates(self):
        services = self.concept_services
        self.assertEqual(services._get_rate(date(2026, 3, 1))._get_base_min(date(2026, 3, 1)), 104748, '2 UVT de 2026')
        suspended = services._get_rate(date(2026, 6, 15))
        self.assertEqual(suspended.base_min_uvt, 4, 'Del 8 de mayo al 30 de junio de 2026 rigió la base anterior')
        self.assertEqual(services._get_rate(date(2026, 8, 1)).base_min_uvt, 2)
        fees = self.env.ref('l10n_co_tax_assistant_ai.concept_wh_fees')
        company_partner = self.env['res.partner'].create({'name': 'PJ', 'is_company': True})
        self.assertEqual(fees._get_rate(date(2026, 8, 1), company_partner).rate, 11)
        special = self.env.ref('l10n_co_tax_assistant_ai.concept_self_wh_special')
        ciiu = self.env.ref('account_tax.classification_4641')
        self.assertTrue(special._get_rate(date(2026, 8, 1), classification=ciiu).rate)
        self.assertFalse(special._get_rate(date(2026, 6, 1), classification=ciiu), 'Tabla anterior no confirmada: sin tarifa')

    def test_factory_bogota(self):
        bogota = self.env.ref('l10n_co_data_bloodo.city_co_150')
        ciiu = self.env.ref('account_tax.classification_4641')
        Municipality = self.env['l10n_co.tax.municipality']
        before = Municipality._get_municipality(bogota, date(2026, 9, 1), self.env.company)
        after = Municipality._get_municipality(bogota, date(2026, 11, 1), self.env.company)
        self.assertEqual(before._get_activity_rate(ciiu, self.env.company)[0], 11.04)
        self.assertEqual(after._get_activity_rate(ciiu, self.env.company)[0], 11, 'Acuerdo 1084 de 2026')
        self.assertEqual(before.ica_form_id, self.env.ref('l10n_co_tax_assistant_ai.form_fun_ica_2017'))
        self.env.ref('l10n_co_tax_assistant_ai.form_fun_ica_2017')._check_lines()
        self.env.ref('l10n_co_tax_assistant_ai.form_reteica_bogota_2026')._check_lines()
        due = self.env['l10n_co.tax.due.date']._get_due_date('fun_ica', 2026, 'bimonthly', 1, '900089420', bogota)
        self.assertEqual(str(due), '2026-04-10')
