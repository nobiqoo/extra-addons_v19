# -*- coding: utf-8 -*-
from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import new_test_user, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


class TaxReturnCommon(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        company = cls.env.company
        cls.bogota = env.ref('l10n_co_data_bloodo.city_co_150')
        cls.medellin = env['res.city'].search([('name', 'ilike', 'Medell'), ('country_id.code', '=', 'CO')], limit=1)
        company.partner_id.write({'city_id': cls.bogota.id, 'is_company': True,
                                  'classification_id': env.ref('account_tax.classification_4641').id})
        company.vat = '900089420'
        # The localization numbers credit notes with their own sequence: the tests use the journal's one
        for journal in env['account.journal'].search([('company_id', '=', company.id), ('type', 'in', ('sale', 'purchase'))]):
            journal.refund_sequence_id = journal.sequence_id
        cls.approver = new_test_user(env, 'aprobador', groups='account.group_account_manager,l10n_co_tax_assistant_ai.group_tax_return_approver')
        cls.config = env['l10n_co.tax.config'].create({
            'user_id': env.user.id, 'iva_periodicity': 'bimonthly', 'control_tolerance': 1000,
            'city_ids': [Command.create({'city_id': cls.bogota.id, 'ica_periodicity': 'bimonthly', 'declare_ads': True})],
        })

        def account(code, name, account_type):
            return env['account.account'].create({'code': code, 'name': name, 'account_type': account_type})

        cls.acc_wh = account('236525', 'Retención servicios', 'liability_current')
        cls.acc_wh_fees = account('236515', 'Retención honorarios', 'liability_current')
        cls.acc_vat_wh = account('236740', 'ReteIVA', 'liability_current')
        cls.acc_vat_gen = account('240801', 'IVA generado', 'liability_current')
        cls.acc_vat_ded = account('240802', 'IVA descontable', 'liability_current')
        cls.acc_vat_rec = account('135517', 'ReteIVA recibida', 'asset_current')
        cls.acc_income = account('413505', 'Ventas', 'income')
        cls.acc_expense = account('513505', 'Servicios', 'expense')

        def concept(code):
            return env.ref(f'l10n_co_tax_assistant_ai.concept_{code}')

        def tax(name, amount, use, tax_account, concept_code):
            return env['account.tax'].create({
                'name': name, 'amount': amount, 'type_tax_use': use, 'amount_type': 'percent',
                'l10n_co_tax_concept_id': concept(concept_code).id,
                'invoice_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                                 Command.create({'repartition_type': 'tax', 'account_id': tax_account.id})],
                'refund_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                                Command.create({'repartition_type': 'tax', 'account_id': tax_account.id})],
            })

        cls.tax_wh_services = tax('RETENCION SERVICIOS 4%', -4, 'purchase', cls.acc_wh, 'wh_services')
        cls.tax_wh_fees = tax('RETENCION HONORARIOS 10%', -10, 'purchase', cls.acc_wh_fees, 'wh_fees')
        cls.tax_vat_ded = tax('IVA DESCONTABLE 19%', 19, 'purchase', cls.acc_vat_ded, 'vat_goods_19')
        cls.tax_vat_wh = tax('RETEIVA 15%', -2.85, 'purchase', cls.acc_vat_wh, 'vat_wh')
        cls.tax_vat_gen = tax('IVA GENERADO 19%', 19, 'sale', cls.acc_vat_gen, 'vat_generated_19')
        cls.tax_vat_rec = tax('RETEIVA RECIBIDA', -2.85, 'sale', cls.acc_vat_rec, 'vat_withholding_received')
        cls.vendor_company = env['res.partner'].create({'name': 'Mantenimientos SAS', 'is_company': True})
        cls.vendor_person = env['res.partner'].create({'name': 'Abogada Pérez', 'is_company': False})
        cls.customer = env['res.partner'].create({'name': 'Cliente SAS', 'is_company': True})

    def _move(self, move_type, partner, lines, day=date(2026, 3, 10), city=None, post=True):
        move = self.env['account.move'].create({
            'move_type': move_type, 'partner_id': partner.id, 'invoice_date': day, 'date': day,
            'city_id': (city or self.bogota).id,
            'invoice_line_ids': [Command.create({
                'name': name, 'quantity': 1, 'price_unit': price, 'account_id': account.id,
                'tax_ids': [Command.set(taxes.ids)], 'city_id': (city or self.bogota).id,
            }) for name, price, account, taxes in lines],
        })
        if post:
            move.action_post()
        return move

    def _return(self, form_type, periodicity='monthly', period=3, city=None, **values):
        tax_return = self.env['l10n_co.tax.return'].create({
            'form_type': form_type, 'year': 2026, 'periodicity': periodicity, 'period': period,
            'city_id': city and city.id, **values})
        tax_return.action_compute()
        return tax_return

    def _value(self, tax_return, code):
        line = tax_return.line_ids.filtered(lambda l: l.code == code)
        self.assertTrue(line, 'Falta el renglón %s' % code)
        return line.amount


@tagged('post_install', '-at_install')
class TestTaxReturn(TaxReturnCommon):

    # ── F350 (casos 1 y 10) ───────────────────────────────────────────────

    def test_f350_balances_and_splits_partner_types(self):
        self._move('in_invoice', self.vendor_company, [('Mantenimiento montacargas', 1000000, self.acc_expense,
                                                        self.tax_wh_services | self.tax_vat_ded | self.tax_vat_wh)])
        self._move('in_invoice', self.vendor_person, [('Honorarios abogada', 2000000, self.acc_expense, self.tax_wh_fees)])
        self._move('in_invoice', self.vendor_company, [('Servicio abril', 5000000, self.acc_expense, self.tax_wh_services)],
                   day=date(2026, 4, 2))
        f350 = self._return('f350')
        self.assertEqual(self._value(f350, '31'), 1000000, 'Base servicios personas jurídicas')
        self.assertEqual(self._value(f350, '44'), 40000)
        self.assertEqual(self._value(f350, '79'), 2000000, 'Base honorarios personas naturales')
        self.assertEqual(self._value(f350, '95'), 200000)
        self.assertEqual(self._value(f350, '29'), 0)
        self.assertEqual(self._value(f350, '131'), 29000, 'ReteIVA 2,85 % de 1.000.000, redondeada a miles')
        self.assertEqual(self._value(f350, '130'), 240000)
        self.assertEqual(self._value(f350, '138'), 269000)
        self.assertEqual(f350.amount_to_pay, 269000)
        self.assertEqual(set(f350.control_ids.mapped('state')), {'ok'})
        line_44 = f350.line_ids.filtered(lambda l: l.code == '44')
        action = line_44.action_open_move_lines()
        self.assertEqual(self.env['account.move.line'].search(action['domain']).tax_line_id, self.tax_wh_services)

    def test_f350_refund_goes_to_line_129(self):
        bill = self._move('in_invoice', self.vendor_company, [('Servicio', 1000000, self.acc_expense, self.tax_wh_services)])
        refund = bill._reverse_moves([{'date': date(2026, 3, 20), 'invoice_date': date(2026, 3, 20)}])
        refund.action_post()
        f350 = self._return('f350')
        self.assertEqual(self._value(f350, '44'), 40000, 'Retención bruta del periodo')
        self.assertEqual(self._value(f350, '129'), 40000, 'Reintegro por la nota crédito')
        self.assertEqual(self._value(f350, '130'), 0)
        self.assertEqual(set(f350.control_ids.mapped('state')), {'ok'})

    def test_f350_unbalanced_manual_entry(self):
        """Caso 10: a manual entry to 2365 without tax turns the control red and blocks approval."""
        self._move('in_invoice', self.vendor_company, [('Servicio', 1000000, self.acc_expense, self.tax_wh_services)])
        manual = self.env['account.move'].create({
            'move_type': 'entry', 'date': date(2026, 3, 15), 'line_ids': [
                Command.create({'account_id': self.acc_expense.id, 'debit': 50000}),
                Command.create({'account_id': self.acc_wh.id, 'credit': 50000}),
            ]})
        manual.action_post()
        f350 = self._return('f350')
        control = f350.control_ids.filtered(lambda c: '130' in c.name)
        self.assertEqual(control.state, 'error')
        self.assertEqual(control.difference, -50000)
        self.assertIn(manual.line_ids.filtered(lambda l: l.account_id == self.acc_wh), control.move_line_ids)
        f350.action_submit_review()
        with self.assertRaisesRegex(UserError, 'no cuadran'):
            f350.with_user(self.approver).action_approve()
        # Con el concepto en el apunte manual, el renglón lo toma y el control cuadra
        manual.button_draft()
        manual.line_ids.filtered(lambda l: l.account_id == self.acc_wh).l10n_co_tax_concept_id = \
            self.env.ref('l10n_co_tax_assistant_ai.concept_wh_services')
        manual.action_post()
        f350.action_back_to_draft()
        f350.action_compute()
        self.assertEqual(self._value(f350, '44'), 90000)
        self.assertFalse(f350.control_error_count)

    # ── F300 (casos 16 y saldo a favor) ───────────────────────────────────

    def test_f300_sales_purchases_returns(self):
        invoice = self._move('out_invoice', self.customer, [('Juego de cama', 2000000, self.acc_income,
                                                              self.tax_vat_gen | self.tax_vat_rec)])
        self._move('in_invoice', self.vendor_company, [('Tela', 500000, self.acc_expense, self.tax_vat_ded)], day=date(2026, 4, 5))
        refund = invoice._reverse_moves([{'date': date(2026, 4, 10), 'invoice_date': date(2026, 4, 10)}])
        refund.invoice_line_ids.price_unit = 200000
        refund.action_post()
        self._move('out_invoice', self.customer, [('Venta sin impuesto', 100000, self.acc_income, self.env['account.tax'])])
        f300 = self._return('f300', 'bimonthly', 2)
        self.assertEqual(self._value(f300, '28'), 2000000)
        self.assertEqual(self._value(f300, '42'), 200000, 'Devolución en ventas')
        self.assertEqual(self._value(f300, '59'), 380000)
        self.assertEqual(self._value(f300, '79'), 38000, 'IVA de la devolución, descontable')
        self.assertEqual(self._value(f300, '51'), 500000)
        self.assertEqual(self._value(f300, '72'), 95000)
        self.assertEqual(self._value(f300, '82'), 380000 - 95000 - 38000)
        # ReteIVA que le practicaron: 2,85 % de 2.000.000 menos la reversada en la nota crédito (2,85 % de 200.000)
        self.assertEqual(self._value(f300, '85'), 51000)
        self.assertEqual(self._value(f300, '81'), 133000, '72 + 79')
        self.assertEqual(self._value(f300, '88'), 380000 - 133000 - 51000)
        self.assertEqual(self._value(f300, '89'), 0)
        warning = f300.warning_ids.filtered(lambda w: 'sin impuesto' in w.message)
        self.assertEqual(warning.severity, 'critical')
        self.assertEqual(set(f300.control_ids.mapped('state')), {'ok'})

    def test_f300_untaxed_income_by_accounts(self):
        """Exchange difference by journal entry goes to line 40 by the accounts of the config, once."""
        acc_exchange = self.env['account.account'].create({'code': '421097', 'name': 'Diferencia en cambio', 'account_type': 'income_other'})
        acc_bank = self.env['account.account'].create({'code': '111097', 'name': 'Banco', 'account_type': 'asset_current'})
        tax_excluded = self.env['account.tax'].create({
            'name': 'IVA Ventas Excluido', 'amount': 0, 'type_tax_use': 'sale',
            'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_vat_excluded').id})
        excluded = self._move('out_invoice', self.customer, [('Gastos reembolsables', 300000, self.acc_income, tax_excluded)])
        # Taxed sale booked to the same account: it stays in line 28, not in line 40
        self._move('out_invoice', self.customer, [('Venta de divisas con IVA', 100000, acc_exchange, self.tax_vat_gen)])
        entry = self.env['account.move'].create({'move_type': 'entry', 'date': date(2026, 3, 31), 'line_ids': [
            Command.create({'name': 'Diferencia en cambio', 'account_id': acc_exchange.id, 'credit': 2500000}),
            Command.create({'name': 'Diferencia en cambio', 'account_id': acc_bank.id, 'debit': 2500000}),
        ]})
        entry.action_post()

        f300 = self._return('f300', 'bimonthly', 2)
        self.assertEqual(self._value(f300, '39'), 300000)
        self.assertEqual(self._value(f300, '40'), 0, 'Sin cuentas en la configuración no se suma nada')

        self.config.vat_not_taxed_account_ids = acc_exchange
        f300.action_compute()
        self.assertEqual(self._value(f300, '28'), 100000)
        self.assertEqual(self._value(f300, '40.2'), 2500000)
        self.assertEqual(self._value(f300, '40'), 2500000)
        self.assertEqual(self._value(f300, '41'), 2900000, '28 + 39 + 40')
        line = f300.line_ids.filtered(lambda l: l.code == '40.2')
        self.assertEqual(line.move_line_ids.move_id, entry)

        # The account prevails over the 0 % tax: the excluded sale of a not taxed account goes to line 40;
        # its credit note stays in the returns line
        refund = excluded._reverse_moves([{'date': date(2026, 4, 10), 'invoice_date': date(2026, 4, 10)}])
        refund.invoice_line_ids.price_unit = 50000
        refund.action_post()
        self.config.vat_not_taxed_account_ids = acc_exchange | self.acc_income
        f300.action_compute()
        self.assertEqual(self._value(f300, '39'), 0)
        self.assertEqual(self._value(f300, '40.1'), 0)
        self.assertEqual(self._value(f300, '40'), 2800000)
        self.assertEqual(self._value(f300, '28'), 100000, 'La venta con IVA sigue gravada aunque la cuenta esté en la lista')
        self.assertEqual(self._value(f300, '42'), 50000)
        self.assertEqual(self._value(f300, '41'), 2900000)
        with self.assertRaises(ValidationError):
            self.config.vat_excluded_account_ids = self.acc_income

    def test_f300_untaxed_purchases(self):
        """Purchases without VAT go to line 54, also when they only carry a withholding or an undeclared tax."""
        tax_inc = self.env['account.tax'].create({
            'name': 'INC Compra 8% Restaurante', 'amount': 8, 'type_tax_use': 'purchase',
            'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_not_declared').id})
        self._move('in_invoice', self.vendor_company, [('Tela', 500000, self.acc_expense, self.tax_vat_ded)])
        self._move('in_invoice', self.vendor_person, [('Transporte', 300000, self.acc_expense, self.env['account.tax'])])
        self._move('in_invoice', self.vendor_company, [('Mantenimiento', 1000000, self.acc_expense, self.tax_wh_services)])
        self._move('in_invoice', self.vendor_company, [('Almuerzo de trabajo', 200000, self.acc_expense, tax_inc)])
        f300 = self._return('f300', 'bimonthly', 2)
        self.assertEqual(self._value(f300, '51'), 500000)
        self.assertEqual(self._value(f300, '54.2'), 1500000)
        self.assertEqual(self._value(f300, '54'), 1500000)
        self.assertEqual(self._value(f300, '55'), 2000000)

    def test_f300_previous_balance_from_filed_return(self):
        self._move('in_invoice', self.vendor_company, [('Tela', 1000000, self.acc_expense, self.tax_vat_ded)], day=date(2026, 1, 15))
        first = self._return('f300', 'bimonthly', 1)
        self.assertEqual(first.amount_in_favor, 190000)
        first.action_submit_review()
        first.with_user(self.approver).action_approve()
        wizard = self.env['l10n_co.tax.return.filing.wizard'].with_user(self.approver).create({
            'return_id': first.id, 'official_number': '3001234567890', 'filing_date': date(2026, 3, 10),
            'official_pdf': 'JVBERi0xLjQK', 'official_pdf_name': 'f300.pdf'})
        wizard.action_confirm()
        self.assertEqual(first.state, 'filed')
        self._move('out_invoice', self.customer, [('Venta', 2000000, self.acc_income, self.tax_vat_gen)], day=date(2026, 3, 15))
        second = self._return('f300', 'bimonthly', 2)
        self.assertEqual(second.previous_return_id, first)
        self.assertEqual(self._value(second, '84'), 190000)
        self.assertEqual(self._value(second, '88'), 190000)

    # ── Sanción, intereses y vencimiento ──────────────────────────────────

    def test_penalty_and_interest(self):
        self._move('in_invoice', self.vendor_company, [('Servicio', 10000000, self.acc_expense, self.tax_wh_services)])
        f350 = self._return('f350')
        self.assertEqual(str(f350.due_date), '2026-04-24', 'Último dígito del NIT 0: décimo sexto día hábil')
        self.assertEqual(self._value(f350, '137'), 0)
        f350.write({'filing_date': date(2026, 6, 10), 'payment_date': date(2026, 6, 10)})
        f350.action_compute()
        # 400.000 de retención, dos meses o fracción de retardo: 10 %, pero no menos de 10 UVT (523.740)
        self.assertEqual(self._value(f350, '137'), 524000)
        self.assertEqual(self._value(f350, '138'), 924000)
        self.assertIn('art. 639', f350.penalty_detail)
        self.assertGreater(f350.interest_amount, 0)
        self.assertIn('47 día(s)', f350.interest_detail)

    # ── ICA Bogotá (caso 9) ───────────────────────────────────────────────

    def test_ica_bogota_by_city(self):
        self._move('out_invoice', self.customer, [('Venta Bogotá', 30000000, self.acc_income, self.tax_vat_gen)])
        self._move('out_invoice', self.customer, [('Venta Medellín', 10000000, self.acc_income, self.tax_vat_gen)],
                   city=self.medellin)
        ica = self._return('fun_ica', 'bimonthly', 2, city=self.bogota)
        self.assertEqual(self._value(ica, '8'), 40000000)
        self.assertEqual(self._value(ica, '9'), 10000000, 'Ingresos de Medellín fuera de Bogotá')
        self.assertEqual(self._value(ica, '16'), 30000000)
        self.assertEqual(self._value(ica, '17'), 331000, '11,04 por mil (CIIU 4641)')
        self.assertEqual(self._value(ica, '21'), 50000, 'Avisos y tableros: 15 %')
        self.assertEqual(self._value(ica, '23'), 0, 'Sin sobretasa bomberil por debajo del umbral')
        self.assertEqual(ica.activity_ids_ica.rate_per_mil, 11.04)
        self.assertEqual(str(ica.due_date), '2026-06-12')

    # ── Ciclo de vida (casos 7, 11 y 13) ──────────────────────────────────

    def test_outdated_and_new_version(self):
        self._move('in_invoice', self.vendor_company, [('Servicio', 1000000, self.acc_expense, self.tax_wh_services)])
        f350 = self._return('f350')
        f350.action_submit_review()
        f350.with_user(self.approver).action_approve()
        with self.assertRaises(UserError):
            f350.write({'filing_date': date(2026, 4, 1), 'control_override': 'x'})
        self._move('in_invoice', self.vendor_company, [('Servicio tardío', 500000, self.acc_expense, self.tax_wh_services)])
        f350.action_check_books()
        self.assertEqual(f350.state, 'outdated')
        self.assertTrue(f350.activity_ids)
        action = f350.action_new_version()
        new = self.env['l10n_co.tax.return'].browse(action['res_id'])
        self.assertTrue(f350.superseded)
        self.assertEqual((new.version, new.previous_version_id), (2, f350))
        self.assertEqual(self._value(new, '44'), 60000)

    def test_approval_requires_approver_group(self):
        f350 = self._return('f350')
        f350.action_submit_review()
        with self.assertRaisesRegex(UserError, 'aprobador'):
            f350.action_approve()

    def test_user_without_accounting(self):
        user = new_test_user(self.env, 'vendedor', groups='base.group_user')
        f350 = self._return('f350')
        with self.assertRaises(AccessError):
            f350.with_user(user).read(['name'])

    def test_scheduled_run(self):
        schedule = self.env['l10n_co.tax.schedule'].create({
            'config_id': self.config.id, 'form_type': 'f350', 'trigger': 'day', 'day_of_month': 3})
        self.config.enabled = True
        schedule._run(date(2026, 4, 5))
        tax_return = self.env['l10n_co.tax.return'].search([('form_type', '=', 'f350'), ('year', '=', 2026), ('period', '=', 3)])
        self.assertTrue(tax_return.line_ids, 'Calculó la retención de marzo')
        self.assertTrue(schedule.last_run)
        tax_return.action_submit_review()
        tax_return.with_user(self.approver).action_approve()
        schedule.last_run = False
        schedule._run(date(2026, 4, 5))
        self.assertEqual(tax_return.state, 'approved', 'Una declaración aprobada no se recalcula')

    # ── Prorrateo de IVA (caso 8) ─────────────────────────────────────────

    def test_prorate(self):
        income_excluded = self.env['account.account'].create({'code': '413510', 'name': 'Ventas excluidas', 'account_type': 'income'})
        tax_excluded = self.env['account.tax'].create({
            'name': 'IVA EXCLUIDO', 'amount': 0, 'type_tax_use': 'sale',
            'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_vat_excluded').id})
        self.config.write({
            'prorate_enabled': True, 'prorate_method': 'analytic',
            'prorate_numerator_account_ids': [Command.set(self.acc_income.ids)],
            'prorate_denominator_account_ids': [Command.set((self.acc_income | income_excluded).ids)],
            'prorate_journal_id': self.env['account.journal'].search([('company_id', '=', self.env.company.id), ('type', '=', 'general')], limit=1).id,
            'prorate_expense_account_id': self.acc_expense.id,
        })
        self._move('out_invoice', self.customer, [('Gravada', 6000000, self.acc_income, self.tax_vat_gen),
                                                  ('Excluida', 4000000, income_excluded, tax_excluded)])
        self._move('in_invoice', self.vendor_company, [('Arriendo bodega', 1000000, self.acc_expense, self.tax_vat_ded)])
        f300 = self._return('f300', 'bimonthly', 2)
        self.assertAlmostEqual(f300.prorate_percent, 60.0)
        self.assertEqual(f300.prorate_common_vat, 190000)
        self.assertEqual(f300.prorate_non_deductible, 76000)
        self.assertEqual(self._value(f300, '39'), 4000000, 'Ingresos excluidos')
        self.assertEqual(self._value(f300, '72'), 190000, 'El F300 no cambia mientras el asiento sea borrador')
        f300.action_propose_prorate_move()
        move = f300.prorate_move_id
        self.assertEqual(move.state, 'draft')
        self.assertEqual(sum(move.line_ids.mapped('debit')), 76000)
        move.action_post()
        f300.action_compute()
        self.assertEqual(self._value(f300, '72'), 114000, 'Publicado el ajuste, el descontable baja')
        self.assertEqual(set(f300.control_ids.mapped('state')), {'ok'})

    def test_prorate_booked_elsewhere(self):
        """The company booked the non deductible VAT in its own entry: the form applies it, no new entry."""
        income_excluded = self.env['account.account'].create({'code': '413510', 'name': 'Ventas excluidas', 'account_type': 'income'})
        acc_assumed = self.env['account.account'].create({'code': '531520', 'name': 'Impuestos asumidos IVA', 'account_type': 'expense'})
        tax_excluded = self.env['account.tax'].create({
            'name': 'IVA EXCLUIDO', 'amount': 0, 'type_tax_use': 'sale',
            'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_vat_excluded').id})
        self.config.write({
            'prorate_enabled': True, 'prorate_method': 'tag',
            'prorate_numerator_account_ids': [Command.set(self.acc_income.ids)],
            'prorate_denominator_account_ids': [Command.set((self.acc_income | income_excluded).ids)],
            'prorate_expense_account_id': acc_assumed.id,
        })
        self._move('out_invoice', self.customer, [('Gravada', 6000000, self.acc_income, self.tax_vat_gen),
                                                  ('Excluida', 4000000, income_excluded, tax_excluded)])
        self._move('in_invoice', self.vendor_company, [('Arriendo bodega', 1000000, self.acc_expense, self.tax_vat_ded)])

        def closing(assumed):
            entry = self.env['account.move'].create({'move_type': 'entry', 'date': date(2026, 4, 30), 'line_ids': [
                Command.create({'name': 'Cierre IVA', 'account_id': self.acc_vat_ded.id, 'credit': 190000}),
                Command.create({'name': 'IVA asumido', 'account_id': acc_assumed.id, 'debit': assumed}),
                Command.create({'name': 'Cierre IVA', 'account_id': self.acc_vat_gen.id, 'debit': 190000 - assumed}),
            ]})
            entry.action_post()
            return entry

        f300 = self._return('f300', 'bimonthly', 2)
        self.assertEqual(self._value(f300, '72'), 190000)
        self.assertTrue(f300.warning_ids.filtered(lambda w: 'Proponga el asiento' in w.message))

        f300.prorate_booked_move_id = closing(76000)
        f300.action_compute()
        self.assertEqual(f300.prorate_non_deductible, 76000)
        self.assertEqual(f300.prorate_booked_amount, 76000)
        self.assertEqual(self._value(f300, '72'), 114000, 'El prorrateo contabilizado baja el descontable')
        self.assertFalse(f300.warning_ids.filtered(lambda w: 'Prorrateo' in w.message))
        with self.assertRaises(UserError):
            f300.action_propose_prorate_move()

        f300.prorate_booked_move_id = closing(50000)
        f300.action_compute()
        self.assertEqual(self._value(f300, '72'), 114000, 'Se declara el prorrateo calculado')
        self.assertTrue(f300.warning_ids.filtered(lambda w: 'diferencia' in w.message),
                        'Avisa que el gasto contabilizado no cuadra con el calculado')

    # ── Borrador en el formulario oficial ─────────────────────────────────

    def _pdf_text(self, tax_return):
        import base64
        import io
        from odoo.tools.pdf import PdfFileReader
        action = tax_return.action_draft_pdf()
        attachment = self.env['ir.attachment'].browse(int(action['url'].split('/')[3].split('?')[0]))
        reader = PdfFileReader(io.BytesIO(base64.b64decode(attachment.datas)), strict=False)
        return [page.extract_text() for page in reader.pages], attachment

    def test_official_pdf_f350(self):
        self._move('in_invoice', self.vendor_company, [('Mantenimiento', 1000000, self.acc_expense, self.tax_wh_services)])
        f350 = self._return('f350')
        self.assertTrue(f350.has_pdf_template)
        pages, attachment = self._pdf_text(f350)
        self.assertEqual(len(pages), 1, 'Sin pagos al exterior no va la hoja 2')
        self.assertIn('1.000.000', pages[0])
        self.assertIn('40.000', pages[0])
        self.assertIn('900089420', pages[0])
        self.assertIn('BORRADOR', pages[0])
        self.assertEqual(attachment.res_id, f350.id)
        # Con un pago al exterior se agrega la hoja 2 con su detalle
        foreign = self.env['account.tax'].create({
            'name': 'RETENCION EXTERIOR 20%', 'amount': -20, 'type_tax_use': 'purchase',
            'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_wh_foreign').id,
            'invoice_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                             Command.create({'repartition_type': 'tax', 'account_id': self.acc_wh.id})],
            'refund_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                            Command.create({'repartition_type': 'tax', 'account_id': self.acc_wh.id})]})
        vendor = self.env['res.partner'].create({'name': 'Software Inc', 'is_company': True, 'country_id': self.env.ref('base.us').id})
        self._move('in_invoice', vendor, [('Licencia', 5000000, self.acc_expense, foreign)])
        f350.action_compute()
        pages, _attachment = self._pdf_text(f350)
        self.assertEqual(len(pages), 2)
        self.assertIn('SIN CONVENIO', pages[1])
        self.assertIn('5.000.000', pages[1])

    def test_official_pdf_f300_and_nit(self):
        self._move('out_invoice', self.customer, [('Venta', 2000000, self.acc_income, self.tax_vat_gen)])
        f300 = self._return('f300', 'bimonthly', 2)
        pages, _attachment = self._pdf_text(f300)
        self.assertIn('2.000.000', pages[0])
        self.assertIn('380.000', pages[0])
        # NIT sin DV en el campo y DV aparte, como lo guarda la localización
        partner = self.env.company.partner_id
        partner.vat = '901361603'
        nit, dv = f300._get_company_nit()
        self.assertEqual(nit, '901361603', 'No se recorta el último dígito del NIT')
        self.assertEqual(dv, '8')
        partner.vat = '901361603-8'
        self.assertEqual(f300._get_company_nit(), ('901361603', '8'))

    def test_f350_self_withholding_refund(self):
        """A credit note on a sale reverses the self-withholding: it goes to line 129 and the control balances."""
        acc_self = self.env['account.account'].create({'code': '236575', 'name': 'Autorretenciones', 'account_type': 'liability_current'})
        acc_advance = self.env['account.account'].create({'code': '135595', 'name': 'Anticipo autorretención', 'account_type': 'asset_current'})

        def tax(name, amount, account, concept):
            return self.env['account.tax'].create({
                'name': name, 'amount': amount, 'type_tax_use': 'sale',
                'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_' + concept).id,
                'invoice_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                                 Command.create({'repartition_type': 'tax', 'account_id': account.id})],
                'refund_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                                Command.create({'repartition_type': 'tax', 'account_id': account.id})]})

        self_wh = tax('AUTORRETENCION ESPECIAL 0.55% CR', 0.55, acc_self, 'self_wh_special')
        advance = tax('ANTICIPO AUTORRETENCION 0.55% DB', -0.55, acc_advance, 'not_declared')
        invoice = self._move('out_invoice', self.customer, [('Venta', 10000000, self.acc_income, self_wh | advance)])
        refund = invoice._reverse_moves([{'date': date(2026, 3, 25), 'invoice_date': date(2026, 3, 25)}])
        refund.invoice_line_ids.price_unit = 2000000
        refund.action_post()
        f350 = self._return('f350')
        self.assertEqual(self._value(f350, '59'), 10000000)
        self.assertEqual(self._value(f350, '68'), 55000)
        self.assertEqual(self._value(f350, '129'), 11000, 'Autorretención reversada por la devolución')
        self.assertEqual(self._value(f350, '130'), 44000)
        self.assertEqual(set(f350.control_ids.mapped('state')), {'ok'})

    def test_f300_imports(self):
        """IVA de importaciones: con la declaración de importación como factura (base = valor en aduana más
        arancel) o como asiento manual con el concepto en la línea del IVA."""
        tax_import = self.env['account.tax'].create({
            'name': 'IVA DESCONTABLE IMPORTACIONES', 'amount': 19, 'type_tax_use': 'purchase',
            'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_vat_imports_19').id,
            'invoice_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                             Command.create({'repartition_type': 'tax', 'account_id': self.acc_vat_ded.id})],
            'refund_repartition_line_ids': [Command.create({'repartition_type': 'base'}),
                                            Command.create({'repartition_type': 'tax', 'account_id': self.acc_vat_ded.id})]})
        dian = self.env['res.partner'].create({'name': 'DIAN - Declaración de importación', 'is_company': True})
        # Valor en aduana 10.000.000 más arancel 1.000.000: base del IVA 11.000.000 (art. 459 E.T.)
        self._move('in_invoice', dian, [('Declaración de importación tela', 11000000, self.acc_expense, tax_import)])
        manual = self.env['account.move'].create({
            'move_type': 'entry', 'date': date(2026, 4, 3), 'ref': 'IVA importación pagado en aduana', 'line_ids': [
                Command.create({'account_id': self.acc_vat_ded.id, 'debit': 380000, 'partner_id': dian.id,
                                'l10n_co_tax_concept_id': self.env.ref('l10n_co_tax_assistant_ai.concept_vat_imports_19').id}),
                Command.create({'account_id': self.company_data['default_account_payable'].id, 'credit': 380000,
                                'partner_id': dian.id}),
            ]})
        manual.action_post()
        f300 = self._return('f300', 'bimonthly', 2)
        self.assertEqual(self._value(f300, '45'), 11000000, 'Base de importaciones gravadas a la tarifa general')
        self.assertEqual(self._value(f300, '69'), 2090000 + 380000, 'IVA de la factura de importación y del asiento manual')
        self.assertEqual(self._value(f300, '72'), 0, 'No se mezcla con compras nacionales')
        self.assertEqual(set(f300.control_ids.mapped('state')), {'ok'})
