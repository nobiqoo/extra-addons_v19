# -*- coding: utf-8 -*-
import io
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged

from .common import FACTOR, TRIAL_2024, TRIAL_2025, EeffCommon, homo_file, trial_file


@tagged('post_install', '-at_install')
class TestFsExcelSource(EeffCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.vat = '900123456-7'
        cls.template = cls._create_template()
        cls.template.renumber_notes = False

    def _calculated(self, **trials):
        report = self._create_excel_report(self.template, **trials)
        report.action_calculate()
        return report

    def test_import_and_standard_structure(self):
        """CA-01: classifications, notes, mappings, the 4 statements, 3 checks and narrative notes."""
        template = self.template
        self.assertEqual(template.mapping_count, 14)
        self.assertEqual(len(template.classification_ids), 10)
        self.assertEqual(set(template.statement_ids.mapped('code')), {'ESF', 'ERI', 'ECP', 'EFE'})
        self.assertEqual(len(template.check_ids), 3)
        narrative = template.note_ids.filtered(lambda n: n.note_type == 'narrative')
        self.assertEqual(sorted(narrative.mapped('number')), [1, 2, 21, 22])
        note_3 = template.note_ids.filtered(lambda n: n.number == 3)
        self.assertEqual(note_3.title, 'Efectivo y equivalentes de efectivo')
        self.assertIn('{total_actual}', note_3.base_text)
        self.assertEqual(template.mapping_ids.filtered(lambda m: m.code == '1105').detail, 'Caja')
        self.assertEqual(template.classification_ids.filtered(lambda c: c.name == 'Capital social').section, 'equity')
        self.assertIn('14 cuentas creadas', template.message_ids[0].body)
        self.assertFalse(template.formula_issues)
        # a second import updates
        self.env['odone.fs.import.mapping'].create({
            'template_id': template.id, 'file': homo_file(),
            'create_standard': True,
        }).action_import()
        self.assertEqual(template.mapping_count, 14)
        self.assertIn('14 actualizadas', template.message_ids[0].body)
        self.assertEqual(len(template.statement_ids), 4)

    def test_balance_import(self):
        """CA-06: final balance column, parent accounts discarded, the set back to draft."""
        report = self._calculated()
        current = report._get_periods()[0]
        self.assertEqual(len(current.trial_ids), len(TRIAL_2025))
        self.assertEqual(current.trial_ids.filtered(lambda t: t.account_code == '413505').balance, -600 * FACTOR)
        self.assertEqual(report.state, 'calculated')
        self.env['odone.fs.import.balance'].create({
            'report_id': report.id, 'period_id': current.id,
            'file': trial_file(TRIAL_2025, with_parents=False),
            'sheet_name': 'BP 2025',
        }).action_import()
        self.assertEqual(report.state, 'draft')

    def test_figures_and_checks(self):
        """CA-07: Assets = Liabilities + Equity, ERI = ESF result and EFE cash = ESF cash, OK per period."""
        report = self._calculated()
        self.assertFalse(self._issues(report, 'error'), self._issues(report, 'error').mapped('name'))
        total_assets = self._line(report, 'ESF_TOTAL_ACTIVO')
        self.assertEqual((total_assets.amount_1, total_assets.amount_2), (475 * FACTOR, 330 * FACTOR))
        result = self._line(report, 'ERI_RESULTADO')
        self.assertEqual((result.amount_1, result.amount_2), (95 * FACTOR, 70 * FACTOR))
        self.assertEqual(self._line(report, 'ESF_RESULTADO').amount_1, 95 * FACTOR)
        self.assertEqual(self._line(report, 'EFE_FINAL').amount_1, 180 * FACTOR)
        self.assertEqual(self._line(report, 'EFE_OPERACION').amount_1, 120 * FACTOR)
        self.assertEqual(self._line(report, 'EFE_INVERSION').amount_1, -60 * FACTOR)
        self.assertEqual(self._line(report, 'EFE_FINANCIACION').amount_1, 20 * FACTOR)
        ok = self._issues(report, 'ok')
        self.assertEqual(len(ok), 5)  # ESF and ERI in 2 periods, EFE only in the current one
        # cash line takes the note 3 and the longest prefix
        cash = self._line(report, 'ESF_EFECTIVO')
        self.assertEqual(cash.note_numbers, '3')
        caja = report.balance_ids.filtered(lambda b: b.account_code == '110505')
        self.assertEqual(caja.mapping_id.code, '1105')
        # equity changes: the 2024 result is transferred to accumulated results
        cells = report.equity_ids.filtered(lambda c: c.period_index == 0)
        retained = cells.filtered(lambda c: c.column_label == 'Resultados acumulados')
        self.assertEqual(retained.filtered(lambda c: c.row_type == 'transfer').amount, 70 * FACTOR)
        self.assertEqual(retained.filtered(lambda c: c.row_type == 'closing').amount, 70 * FACTOR)
        self.assertEqual(retained.filtered(lambda c: c.row_type == 'other').amount, 0)
        self.assertFalse(report.equity_ids.filtered(lambda c: c.period_index == 1))

    def test_unmapped_account_blocks_approval(self):
        """CA-03 and CA-18."""
        trial = dict(TRIAL_2025, **{'999505': 5, '110505': 145})
        report = self._calculated(trials=(trial, TRIAL_2024))
        errors = self._issues(report, 'error').filtered(lambda i: i.category == 'unmapped')
        # the assets lose the 5 of the unmapped account: the balance checks fail too
        self.assertEqual(len(errors), 1)
        self.assertEqual((errors.account_code, errors.amount, errors.period_label), ('999505', 5 * FACTOR, '2025'))
        self.assertIn('Cuenta sin homologar', errors.name)
        self.assertEqual(report.error_count, 3)
        with self.assertRaisesRegex(UserError, '3 error'):
            report.action_approve()

    def test_unknown_formula_code(self):
        """CA-08."""
        esf = self.template.statement_ids.filtered(lambda s: s.code == 'ESF')
        self.env['odone.fs.statement.line'].create({
            'statement_id': esf.id, 'code': 'ESF_PRUEBA', 'name': 'Prueba', 'line_type': 'formula',
            'formula': 'ESF_TOTAL_ACTIVO + NO_EXISTE'})
        self.assertIn('NO_EXISTE', self.template.formula_issues)
        report = self._calculated()
        error = self._issues(report, 'error')
        self.assertEqual(len(error), 1)
        self.assertIn('Fórmula sin resolver', error.name)
        self.assertIn('NO_EXISTE', error.name)

    def test_formula_cycle(self):
        esf = self.template.statement_ids.filtered(lambda s: s.code == 'ESF')
        with self.assertRaisesRegex(ValidationError, 'circular'), self.env.cr.savepoint():
            self.env['odone.fs.statement.line'].create([
                {'statement_id': esf.id, 'code': 'CICLO_A', 'name': 'A', 'line_type': 'formula', 'formula': 'CICLO_B'},
                {'statement_id': esf.id, 'code': 'CICLO_B', 'name': 'B', 'line_type': 'formula',
                 'formula': 'CICLO_A + 1'},
            ])
        # _prev is not a cycle
        self.env['odone.fs.statement.line'].create({
            'statement_id': esf.id, 'code': 'SIN_CICLO', 'name': 'C', 'line_type': 'formula',
            'formula': 'SIN_CICLO_prev + 1'})

    def test_classification_with_two_notes(self):
        """CA-09: warning and both numbers in the Nota column."""
        efectivo = self.template.classification_ids.filtered(lambda c: c.name == 'Efectivo y equivalentes de efectivo')
        note_4 = self.template.note_ids.filtered(lambda n: n.number == 4)
        self.env['odone.fs.mapping'].create({
            'template_id': self.template.id, 'code': '1110', 'classification_id': efectivo.id, 'note_id': note_4.id})
        report = self._calculated()
        warning = self._issues(report, 'warning')
        self.assertEqual(len(warning), 1)
        self.assertIn('3, 4', warning.name)
        self.assertEqual(self._line(report, 'ESF_EFECTIVO').note_numbers, '3, 4')

    def test_renumber_and_hidden_note(self):
        """CA-10: the note in zero (20 Inventarios) is hidden and the others are consecutive from 1."""
        self.template.renumber_notes = True
        report = self._calculated()
        notes = report.note_result_ids
        inventory = notes.filtered(lambda n: n.title == 'Inventarios')
        self.assertFalse(inventory.visible)
        visible = notes.filtered('visible').sorted('display_number')
        self.assertEqual(visible.mapped('display_number'), list(range(1, len(visible) + 1)))
        cash_note = notes.filtered(lambda n: n.note_id.number == 3)
        self.assertEqual(cash_note.display_number, 3)  # notes 1 and 2 are the narrative ones
        receivable_note = notes.filtered(lambda n: n.note_id.number == 4)
        self.assertEqual(self._line(report, 'ESF_DEUDORES_COMERCIALES').note_numbers, str(receivable_note.display_number))
        self.assertEqual(notes.filtered(lambda n: n.title.startswith('Hechos')).display_number, len(visible) - 1)

    def test_note_text_and_detail(self):
        """CA-11: variables with thousands separator and percentage; detail grouped by Detalle."""
        report = self._calculated()
        note = report.note_result_ids.filtered(lambda n: n.note_id.number == 3)
        self.assertIn('31/12/2025', note.text)
        self.assertIn('180.000', note.text)
        self.assertIn('80,0%', note.text)
        self.assertEqual(note.detail_ids.mapped('name'), ['Caja', 'Bancos'])
        self.assertEqual(note.detail_ids.mapped('amount_1'), [150 * FACTOR, 30 * FACTOR])
        self.assertEqual(note.referenced_in, 'Efectivo y equivalentes de efectivo')
        ppe = report.note_result_ids.filtered(lambda n: n.note_id.number == 5)
        self.assertEqual(ppe.detail_ids.mapped('amount_1'), [260 * FACTOR, -45 * FACTOR])

    def test_scale_thousands(self):
        """CA-17 and the rounding per line: totals add up what is presented."""
        self.template.scale = '1000'
        report = self._calculated()
        self.assertEqual(self._line(report, 'ESF_TOTAL_ACTIVO').display_1, 475)
        data = report._get_presentation_data()
        esf = next(s for s in data['statements'] if s['statement'].code == 'ESF')
        total = next(line for line in esf['lines'] if line['name'] == 'TOTAL ACTIVO')
        self.assertEqual(total['formatted'], ['475', '330'])
        # equity and cash flow do not show the oldest period
        efe = next(s for s in data['statements'] if s['statement'].code == 'EFE')
        self.assertEqual(efe['periods'], ['2025'])
        # equity components in zero are not presented
        ecp = next(s for s in data['statements'] if s['statement'].code == 'ECP')
        self.assertEqual(ecp['equity']['columns'], ['Capital social', 'Resultados acumulados', 'Resultado del período', 'Total'])

    def test_ai_write_and_lock(self):
        """CA-12, CA-13 and CA-14."""
        report = self._calculated()
        notes = report.note_result_ids.filtered('visible')
        locked = notes.filtered(lambda n: n.note_id.number == 3)
        locked.text = '<p>Texto del contador</p>'
        self.assertTrue(locked.locked)
        self.assertEqual(locked.text_source, 'manual')
        Ai = type(self.env['odone.fs.ai'])
        answer = ('```html\n<p>Texto IA [COMPLETAR]</p>\n```', {'input': 10, 'output': 5})
        with patch.object(Ai, '_generate', return_value=answer) as generate:
            report.action_ai_write_notes()
        self.assertEqual(generate.call_count, len(notes) - 1)
        others = notes - locked
        self.assertTrue(all(n.text == '<p>Texto IA [COMPLETAR]</p>' for n in others))
        self.assertEqual(set(others.mapped('text_source')), {'ai'})
        self.assertIn('Texto del contador', locked.text)
        self.assertIn('Notas redactadas con IA: %s' % len(others), report.message_ids[0].body)
        # recalculating keeps the locked text and the AI texts
        report.action_calculate()
        self.assertIn('Texto del contador', locked.text)
        self.assertTrue(all(n.text_source == 'ai' and not n.ai_outdated for n in others))
        # provider error: no note changes
        with patch.object(Ai, '_generate', side_effect=UserError('Sin API key')):
            with self.assertRaisesRegex(UserError, 'Sin API key'):
                report.action_ai_write_notes()
        self.assertTrue(all(n.text == '<p>Texto IA [COMPLETAR]</p>' for n in others))

    def test_ai_prompt_has_no_partners(self):
        report = self._calculated()
        note = report.note_result_ids.filtered(lambda n: n.note_id.number == 3)
        system_prompt, user_prompt = note._ai_prompts()
        self.assertIn('[COMPLETAR]', system_prompt)
        self.assertIn('900123456-7', user_prompt)
        self.assertIn('Caja | 150.000 | 100.000', user_prompt)
        self.assertIn('Menciona la liquidez.', user_prompt)
        self.assertNotIn('110505', user_prompt)

    def test_ai_without_key(self):
        """CA-14: clear message when the API key is missing."""
        self.env['ir.config_parameter'].sudo().set_param('odone_eeff_notas.ai_api_key', '')
        self.env['ir.config_parameter'].sudo().set_param('odone_eeff_notas.ai_provider', 'anthropic')
        report = self._calculated()
        before = report.note_result_ids.mapped('text')
        with self.assertRaisesRegex(UserError, 'API key'):
            report.action_ai_write_notes()
        self.assertEqual(report.note_result_ids.mapped('text'), before)

    def test_pdf_and_xlsx(self):
        """CA-15 and CA-16."""
        import openpyxl  # noqa: PLC0415
        self.template.write({'legal_rep_name': 'Ana Pérez', 'accountant_name': 'Luis Gómez', 'accountant_tp': '123-T'})
        report = self._calculated()
        html, __ = self.env['ir.actions.report']._render_qweb_html('odone_eeff_notas.action_report_fs', report.ids)
        html = html.decode()
        for text in ('Estado de situación financiera', 'Estado de flujos de efectivo', 'NIT 900123456-7',
                     'TOTAL ACTIVO', '475.000', 'Nota 3. Efectivo', 'T.P. 123-T', 'Variación $', 'Saldo inicial'):
            self.assertIn(text, html)
        workbook = openpyxl.load_workbook(io.BytesIO(report._generate_xlsx()))
        self.assertEqual(workbook.sheetnames, ['ESF', 'ERI', 'ECP', 'EFE', 'Notas', 'Balance homologado', 'Validaciones'])
        balance = workbook['Balance homologado']
        self.assertTrue(balance.auto_filter.ref)
        esf = workbook['ESF']
        values = [row for row in esf.iter_rows(values_only=True) if row[0] == 'TOTAL ACTIVO']
        self.assertEqual(values[0][2:4], (475 * FACTOR, 330 * FACTOR))
        total_row = next(row for row in esf.iter_rows() if row[0].value == 'TOTAL ACTIVO')
        self.assertEqual(total_row[2].number_format, '#,##0;(#,##0);"-"')

    def test_approval_flow(self):
        """CA-19: an approved set cannot be recalculated until it goes back to draft; the outputs are attached."""
        report = self._calculated()
        report.action_approve()
        self.assertEqual(report.state, 'approved')
        attachments = self.env['ir.attachment'].search([('res_model', '=', report._name), ('res_id', '=', report.id)])
        self.assertEqual(sorted(a.name.rsplit('.', 1)[1] for a in attachments), ['pdf', 'xlsx'])
        with self.assertRaisesRegex(UserError, 'aprobado'):
            report.action_calculate()
        with self.assertRaisesRegex(UserError, 'aprobado'):
            report.note_result_ids[0].text = '<p>cambio</p>'
        report.action_draft()
        report.action_calculate()
        self.assertEqual(report.state, 'calculated')

    def test_drilldown(self):
        report = self._calculated()
        action = self._line(report, 'ESF_EFECTIVO').action_open_detail()
        balances = self.env['odone.fs.report.balance'].search(action['domain'])
        self.assertEqual(sorted(balances.mapped('account_code')), ['110505', '111005'])
        action = self._line(report, 'EFE_DEPRECIACION').action_open_detail()
        self.assertEqual(self.env['odone.fs.report.balance'].search(action['domain']).account_code, '516015')

    def test_readonly_user(self):
        """CA-20: read-only accounting users see sets and formats but cannot create nor edit them."""
        report = self._calculated()
        user = new_test_user(self.env, login='eeff_readonly', groups='account.group_account_readonly')
        self.assertTrue(report.with_user(user).name)
        self.assertTrue(self.template.with_user(user).name)
        with self.assertRaises(AccessError):
            self.env['odone.fs.report'].with_user(user).create({
                'name': 'x', 'template_id': self.template.id, 'date_to': '2025-12-31'})
        with self.assertRaises(AccessError):
            self.template.with_user(user).write({'name': 'x'})
        with self.assertRaises(AccessError):
            report.with_user(user).write({'name': 'x'})

    def test_billing_administrator(self):
        """In Odoo 19 the billing administrator does not imply the accountant group: it must still operate the sets."""
        user = new_test_user(self.env, login='eeff_manager', groups='account.group_account_manager')
        self.assertFalse(user.has_group('account.group_account_user'))
        report = self._create_excel_report(self.template.with_user(user))
        report.with_user(user).action_calculate()
        self.assertEqual(report.state, 'calculated')
        menu = self.env.ref('odone_eeff_notas.menu_fs_report')
        self.assertIn(menu.id, self.env['ir.ui.menu'].with_user(user)._visible_menu_ids())
