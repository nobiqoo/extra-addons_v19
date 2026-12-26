# -*- coding: utf-8 -*-
from datetime import date

from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged('post_install', '-at_install', 'mag_media')
class TestMagMedia(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        env = cls.env
        cls.company = env.company
        Account = env['account.account']
        cls.acc_fees = Account.create({'code': '519595', 'name': 'Gastos diversos', 'account_type': 'expense'})
        cls.acc_clean = Account.create({'code': '513505', 'name': 'Aseo y vigilancia', 'account_type': 'expense'})
        cls.acc_other = Account.create({'code': '529595', 'name': 'Otros gastos de ventas', 'account_type': 'expense'})
        cls.acc_bank = Account.create({'code': '111005', 'name': 'Banco prueba', 'account_type': 'asset_cash'})
        cls.journal = env['account.journal'].create({'name': 'Exógena prueba', 'code': 'EXOG', 'type': 'general'})
        nit = env.ref('l10n_co.rut')
        cls.p_big = env['res.partner'].create({'name': 'Proveedor Grande SAS', 'vat': '900123456',
                                               'l10n_latam_identification_type_id': nit.id, 'street': 'Calle 1'})
        cls.p_small = env['res.partner'].create({'name': 'Pequeño SAS', 'vat': '800111222',
                                                 'l10n_latam_identification_type_id': nit.id, 'street': 'Calle 2'})
        cls._move('2025-03-01', [(cls.acc_fees, cls.p_big, 300000), (cls.acc_fees, cls.p_small, 80000),
                                 (cls.acc_clean, cls.p_small, 50000), (cls.acc_other, cls.p_big, 70000)])
        # Configuración 2025 copiada de las plantillas
        env['mag.media.year.wizard'].create({'target_year': 2025}).action_create()
        cls.f1001 = env['mag.media']._get_year_format('1001', 2025)
        cls._concept(cls.f1001, '5016', 'M').account_ids = [(4, cls.acc_fees.id)]
        cls._concept(cls.f1001, '5004', 'M').account_ids = [(4, cls.acc_clean.id)]

    @classmethod
    def _move(cls, day, lines):
        vals = []
        for account, partner, amount in lines:
            vals.append((0, 0, {'account_id': account.id, 'partner_id': partner.id, 'debit': amount, 'name': 'x'}))
            vals.append((0, 0, {'account_id': cls.acc_bank.id, 'credit': amount, 'name': 'x'}))
        move = cls.env['account.move'].create({'move_type': 'entry', 'journal_id': cls.journal.id, 'date': day,
                                               'line_ids': vals})
        move.action_post()
        return move

    @staticmethod
    def _concept(report, concept_code, letter):
        return report.line_ids.filtered(lambda l: l.code == concept_code).concept_ids.filtered(
            lambda c: c.sequence == letter)

    def _prepare_spec(self, report):
        report.action_detect_columns()
        report.action_suggest_sources()
        report.engine = 'spec'

    # ── Año gravable ────────────────────────────────────────────────────────

    def test_year_copy_keeps_accounts_and_template(self):
        template = self.env.ref('l10n_co_magnetic_media.form_1001')
        self.assertEqual(self.f1001.template_id, template)
        self.assertEqual(len(self.f1001.line_ids), len(template.line_ids))
        self.assertFalse(self.f1001.sudo().query, 'La copia usa la consulta de la plantilla')
        self.assertTrue(self.f1001._get_query())
        self.assertIn(self.acc_fees, self._concept(self.f1001, '5016', 'M').account_ids)
        self.assertNotIn(self.acc_fees, self._concept(template, '5016', 'M').account_ids)
        self.assertEqual(self.f1001.balance_prefixes, '5,6,7')
        f2026 = self.f1001._copy_to_year(2026)
        self.assertIn(self.acc_fees, self._concept(f2026, '5016', 'M').account_ids)
        self.assertEqual(self.env['mag.media']._find_config('1001', 2027), f2026)

    # ── Motores y validaciones ──────────────────────────────────────────────

    def test_spec_engine_minor_amounts_and_engine_comparison(self):
        self._prepare_spec(self.f1001)
        rows, alerts = self.f1001._generate(date(2025, 1, 1), date(2025, 12, 31))
        id_col = self.f1001.column_ids.filtered(lambda c: c.source == 'vat').name
        concept_col = self.f1001.column_ids.filtered(lambda c: c.source == 'concept').name
        m_col = self.f1001.column_ids.filtered(lambda c: c.amount_key == 'M').name
        detail = [(r[concept_col], r[id_col], r[m_col]) for r in rows if r[id_col] != '222222222']
        minor = {r[concept_col]: r[m_col] for r in rows if r[id_col] == '222222222'}
        self.assertEqual(detail, [('5016', '900123456', 300000)])
        self.assertEqual(minor, {'5016': 80000, '5004': 50000})
        # Mismo resultado que la consulta SQL corregida
        self.assertEqual(self.f1001._compare_engines(date(2025, 1, 1), date(2025, 12, 31)), [])

    def test_validation_finds_unmapped_account_and_balance_difference(self):
        result = self.f1001._validate_period(date(2025, 1, 1), date(2025, 12, 31))
        unmapped = [i for i in result['issues'] if i['tipo'] == 'sin relacionar']
        self.assertTrue(any('529595' in i['cuenta'] for i in unmapped))
        group = {r['grupo']: r for r in result['balance']}['5295']
        self.assertEqual(group['diferencia'], 70000)
        self.assertEqual(group['reportado'], 0)

    def test_negative_balance_alert(self):
        self._concept(self.f1001, '5016', 'M').type = 'sf'
        credit = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': self.journal.id, 'date': '2025-07-01', 'line_ids': [
                (0, 0, {'account_id': self.acc_fees.id, 'partner_id': self.p_big.id, 'credit': 500000, 'name': 'x'}),
                (0, 0, {'account_id': self.acc_bank.id, 'debit': 500000, 'name': 'x'})]})
        credit.action_post()
        result = self.f1001._validate_period(date(2025, 1, 1), date(2025, 12, 31))
        self.assertTrue([i for i in result['issues'] if i['tipo'] == 'signo' and '519595' in i['cuenta']])

    def test_export_creates_run_with_sheets(self):
        self._prepare_spec(self.f1001)
        self.f1001.confirm()
        wizard = self.env['mag.media.wizard'].with_context(active_id=self.f1001.id, active_model='mag.media').create(
            {'compare_engines': True})
        self.assertEqual(wizard.date_from, date(2025, 1, 1))
        action = wizard.export()
        run = self.f1001.run_ids[:1]
        self.assertIn(str(run.attachment_id.id), action['url'])
        self.assertEqual(run.row_count, 3)
        self.assertEqual(run.minor_count, 2)
        self.assertTrue(run.validation_count)
        self.assertTrue(run.issue_ids.filtered(lambda i: i.kind == 'validation'))
        summary = run._summary()
        self.assertNotIn('900123456', str(summary), 'El resumen no lleva datos de terceros')

    def test_accounting_user_exports_without_seeing_query(self):
        user = new_test_user(self.env, 'contador_mm', groups='account.group_account_user,base.group_user')
        report = self.f1001.with_user(user)
        with self.assertRaises(AccessError):
            report.read(['query'])
        self.f1001.confirm()
        run = report._export(date(2025, 1, 1), date(2025, 12, 31))
        self.assertTrue(run.attachment_id)

    def test_uvt_threshold(self):
        f1008 = self.env['mag.media']._get_year_format('1008', 2025)
        f1008.write({'threshold_unit': 'uvt', 'smaller_amount_uvt': 12})
        f1008._apply_uvt_threshold(2025)
        self.assertEqual(f1008.smaller_amount, round(12 * 49799))

    # ── Relación de cuentas ─────────────────────────────────────────────────

    def test_proposals_bulk_low_confidence_correction_and_learning(self):
        Proposal = self.env['mag.media.account.proposal']
        candidates = {c['account'] for c in Proposal._candidate_accounts(2025)}
        self.assertIn(self.acc_other, candidates)
        self.assertNotIn(self.acc_fees, candidates)
        c5016 = self._concept(self.f1001, '5016', 'M')
        c5004 = self._concept(self.f1001, '5004', 'M')
        low = Proposal.create({'tax_year': 2025, 'account_id': self.acc_other.id, 'concept_col_id': c5016.id,
                               'line_id': c5016.line_id.id, 'format_id': self.f1001.id, 'confidence': 'low'})
        exclude = Proposal.create({'tax_year': 2025, 'account_id': self.acc_bank.id, 'kind': 'exclude',
                                   'confidence': 'high'})
        with self.assertRaises(UserError):
            (low | exclude).action_approve()
        low.action_approve()
        self.assertIn(self.acc_other, c5016.account_ids)
        self.assertEqual(low.decided_by_id, self.env.user)
        # El contador corrige: va al 5004 y aprende la regla por prefijo
        self.env['mag.media.proposal.correct.wizard'].with_context(default_proposal_id=low.id).create({
            'proposal_id': low.id, 'concept_col_id': c5004.id, 'reason': 'Es un servicio de aseo',
            'account_prefix': '5295'}).action_apply()
        self.assertNotIn(self.acc_other, c5016.account_ids)
        self.assertIn(self.acc_other, c5004.account_ids)
        rule = self.env['mag.media.lesson'].search([('kind', '=', 'rule'), ('account_prefix', '=', '5295')])
        self.assertEqual(rule.state, 'learned')
        # Año siguiente: una cuenta nueva del mismo prefijo se propone por la regla
        f2026 = self.f1001._copy_to_year(2026)
        acc_new = self.env['account.account'].create({'code': '529596', 'name': 'Otros 2', 'account_type': 'expense'})
        self._move('2026-02-01', [(acc_new, self.p_big, 10000)])
        created, remaining = Proposal._propose_deterministic(2026)
        new = created.filtered(lambda p: p.account_id == acc_new)
        self.assertEqual(new.source, 'rule')
        self.assertEqual(new.concept_col_id, self._concept(f2026, '5004', 'M'))
        self.assertEqual(new.confidence, 'high')

    def test_history_proposal(self):
        Proposal = self.env['mag.media.account.proposal']
        c5016 = self._concept(self.f1001, '5016', 'M')
        p = Proposal.create({'tax_year': 2025, 'account_id': self.acc_other.id, 'concept_col_id': c5016.id,
                             'line_id': c5016.line_id.id, 'format_id': self.f1001.id, 'confidence': 'medium'})
        p.action_approve()
        f2026 = self.f1001._copy_to_year(2026)
        self._concept(f2026, '5016', 'M').account_ids = [(3, self.acc_other.id)]
        self._move('2026-02-01', [(self.acc_other, self.p_big, 10000)])
        created, __ = Proposal._propose_deterministic(2026)
        hist = created.filtered(lambda x: x.account_id == self.acc_other)
        self.assertEqual(hist.source, 'history')
        self.assertEqual(hist.concept_col_id, self._concept(f2026, '5016', 'M'))

    # ── Norma ──────────────────────────────────────────────────────────────

    def test_resolution_changes_apply_only_to_their_year(self):
        resolution = self.env['mag.media.resolution'].create({'name': 'Resolución 000233 de 2025', 'year_from': 2026})
        resolution._load_specs({'formats': [
            {'code': '1001', 'concepts_complete': False, 'columns_complete': False,
             'concepts': [{'code': '5103', 'name': 'Concepto nuevo', 'article': 'Art. 4'}]},
            {'code': '1008', 'threshold_amount': 12, 'threshold_unit': 'uvt', 'threshold_article': 'Art. 9',
             'concepts': [], 'columns': []},
            {'code': '1007', 'concepts_complete': False,
             'rules': [{'description': 'Las copropiedades no reportan cuotas de administración, intereses de '
                                       'mora ni multas', 'article': 'Art. 11'}]},
            {'code': '1647', 'name': 'Ingresos recibidos para terceros', 'concepts_complete': True,
             'columns_complete': True, 'concepts': [{'code': '4001', 'name': 'Ingresos para terceros'}],
             'columns': [{'name': 'Concepto', 'col_type': 'code'}, {'name': 'Tipo de documento'},
                         {'name': 'Número de identificación'}, {'name': 'Valor total de la operación'}]},
        ]})
        resolution.action_compare()
        changes = resolution.change_ids
        by_type = {(c.format_code, c.change_type): c for c in changes}
        self.assertEqual(set(by_type), {('1001', 'concept_new'), ('1008', 'threshold'), ('1007', 'rule'),
                                        ('1647', 'format_new')})
        with self.assertRaises(UserError):
            changes.action_accept()  # línea por línea
        by_type[('1001', 'concept_new')].action_accept()
        by_type[('1008', 'threshold')].action_accept()
        by_type[('1007', 'rule')].action_accept()
        by_type[('1647', 'format_new')].action_accept()
        f1001_2026 = self.env['mag.media']._get_year_format('1001', 2026)
        self.assertTrue(f1001_2026.line_ids.filtered(lambda l: l.code == '5103').concept_ids)
        self.assertFalse(self.f1001.line_ids.filtered(lambda l: l.code == '5103'), '2025 no cambia')
        self.assertIn(self.acc_fees, self._concept(f1001_2026, '5016', 'M').account_ids)
        f1008_2026 = self.env['mag.media']._get_year_format('1008', 2026)
        self.assertEqual(f1008_2026.smaller_amount, round(12 * 52374))
        self.assertEqual(self.env['mag.media']._get_year_format('1008', 2025).smaller_amount, 500000)
        f1647 = self.env['mag.media']._get_year_format('1647', 2026)
        self.assertTrue(f1647.pending_source)
        self.assertEqual(f1647.engine, 'spec')
        self.assertEqual(f1647.column_ids.filtered(lambda c: c.source == 'amount').amount_key, 'D')
        self.assertTrue(self.env['mag.media.lesson'].search([('kind', '=', 'norm'), ('format_code', '=', '1007')]))
        self.assertEqual(resolution.state, 'applied')
        decided = changes.filtered(lambda c: c.state == 'applied')
        self.assertEqual(len(decided), 4)
        self.assertTrue(all(c.decided_by_id and c.decided_on for c in decided))
        # Una resolución posterior se compara contra la configuración vigente (con 5103 ya aplicado)
        later = self.env['mag.media.resolution'].create({'name': 'Resolución posterior', 'year_from': 2026,
                                                          'modifies_id': resolution.id})
        later._load_specs({'formats': [{'code': '1001', 'concepts_complete': False,
                                        'concepts': [{'code': '5103', 'name': 'Concepto nuevo'},
                                                     {'code': '5104', 'name': 'Otro concepto'}]}]})
        later.action_compare()
        self.assertEqual(later.change_ids.mapped('target'), ['5104'])

    def test_renumbered_concept_moves_accounts(self):
        resolution = self.env['mag.media.resolution'].create({'name': 'R renumera', 'year_from': 2026})
        resolution._load_specs({'formats': [{'code': '1001', 'concepts_complete': False, 'concepts': [
            {'code': '5199', 'name': 'Los demás costos y deducciones', 'replaces': '5016'}]}]})
        resolution.action_compare()
        change = resolution.change_ids
        self.assertEqual(change.change_type, 'concept_renumbered')
        self.assertIn('519595', change.affected)
        change.action_accept()
        f2026 = self.env['mag.media']._get_year_format('1001', 2026)
        self.assertIn(self.acc_fees, self._concept(f2026, '5199', 'M').account_ids)
        self.assertTrue(self._concept(self.f1001, '5016', 'M'), '2025 conserva el código anterior')
