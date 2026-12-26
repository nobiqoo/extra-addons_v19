# -*- coding: utf-8 -*-
from odoo.tests import BaseCase, tagged

from ..tools import cleaner, engine, spec_diff

COLUMNS_1001 = [
    {'name': 'Concepto', 'source': 'concept'},
    {'name': 'Tipo documento', 'source': 'doc_type', 'value_map': '50:42'},
    {'name': 'Número de identificación', 'source': 'vat'},
    {'name': 'Razón social', 'source': 'company_name'},
    {'name': 'Dirección', 'source': 'address'},
    {'name': 'Pago deducible', 'source': 'amount', 'amount_key': 'M', 'role': 'payment', 'threshold_base': True},
    {'name': 'Pago no deducible', 'source': 'amount', 'amount_key': 'N', 'role': 'payment', 'threshold_base': True},
    {'name': 'Retención renta', 'source': 'amount', 'amount_key': 'Q', 'role': 'withholding'},
]
PARTNERS = {
    1: {'doc_type': '31', 'vat': '900123456', 'name': 'PROVEEDOR GRANDE SAS', 'address': 'CALLE 1'},
    2: {'doc_type': '31', 'vat': '800111222', 'name': 'PEQUEÑO SAS', 'address': 'CALLE 2'},
    3: {'doc_type': '50', 'vat': 'X99', 'name': 'FOREIGN LTD', 'address': 'MAIN ST'},
}


@tagged('post_install', '-at_install', 'mag_media')
class TestEngine(BaseCase):

    def _build(self, aggregates, threshold=100000, policy='alert_abs'):
        return engine.build_rows(aggregates, COLUMNS_1001, PARTNERS, {
            'threshold': threshold, 'negative_policy': policy, 'year': 2025,
            'minor_partner': {'address': 'DIRECCION INFORMANTE', 'state_code': '11'},
            'accounts': {10: '519595 Gasto', 11: '513505 Aseo'}})

    def test_minor_amounts_by_concept_and_partner(self):
        """50.000 en el 5004 y 80.000 en el 5016: el tercero va a cuantías menores en ambos conceptos."""
        rows, alerts = self._build([
            {'concept': '5004', 'key': 'M', 'partner_id': 2, 'account_id': 10, 'amount': 50000},
            {'concept': '5016', 'key': 'M', 'partner_id': 2, 'account_id': 11, 'amount': 80000},
            {'concept': '5016', 'key': 'M', 'partner_id': 1, 'account_id': 11, 'amount': 300000},
        ])
        detail = [r for r in rows if r['Número de identificación'] != '222222222']
        minor = {r['Concepto']: r for r in rows if r['Número de identificación'] == '222222222'}
        self.assertEqual([(r['Concepto'], r['Número de identificación']) for r in detail], [('5016', '900123456')])
        self.assertEqual(minor['5004']['Pago deducible'], 50000)
        self.assertEqual(minor['5016']['Pago deducible'], 80000)
        self.assertEqual(minor['5016']['Tipo documento'], '43')
        self.assertEqual(minor['5016']['Razón social'], 'CUANTIAS MENORES')
        self.assertEqual(minor['5016']['Dirección'], 'DIRECCION INFORMANTE')
        self.assertFalse(alerts)

    def test_threshold_uses_deductible_plus_non_deductible(self):
        rows, __ = self._build([
            {'concept': '5016', 'key': 'M', 'partner_id': 2, 'account_id': 10, 'amount': 60000},
            {'concept': '5016', 'key': 'N', 'partner_id': 2, 'account_id': 11, 'amount': 40000},
            {'concept': '5016', 'key': 'Q', 'partner_id': 2, 'account_id': 11, 'amount': 4000},
        ])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['Número de identificación'], '800111222')
        self.assertEqual(rows[0]['Retención renta'], 4000)

    def test_negative_is_alerted_never_silent(self):
        for policy, expected in (('alert_abs', 150000), ('alert_keep', -150000), ('alert_zero', 0)):
            rows, alerts = self._build([
                {'concept': '5016', 'key': 'M', 'partner_id': 1, 'account_id': 10, 'amount': -150000},
            ], policy=policy)
            self.assertEqual(rows[0]['Pago deducible'], expected)
            self.assertEqual(len(alerts), 1)
            self.assertIn('Signo contrario', alerts[0]['problema'])
            self.assertIn('519595', alerts[0]['problema'])

    def test_value_map_and_rounding(self):
        rows, __ = self._build([
            {'concept': '5016', 'key': 'M', 'partner_id': 3, 'account_id': 10, 'amount': 200000.5},
        ])
        self.assertEqual(rows[0]['Tipo documento'], '42')
        self.assertEqual(rows[0]['Pago deducible'], 200001)
        self.assertEqual(engine.round_amount(1234, 'tens'), 1230)
        self.assertEqual(engine.round_amount(1500, 'thousands'), 2000)

    def test_withholding_without_payment(self):
        rows = [{'Pago deducible': 0, 'Pago no deducible': 0, 'Retención renta': 3500}]
        alerts = engine.withholding_without_payment(rows, COLUMNS_1001)
        self.assertEqual(len(alerts), 1)

    def test_guess_source(self):
        letters = {'Pago o abono en cuenta deducible': 'M', 'Pago o abono en cuenta no deducible': 'N'}
        self.assertEqual(engine.guess_source('Primer apellido del informado'), ('lastname1', False))
        self.assertEqual(engine.guess_source('Código municipio'), ('city_code', False))
        self.assertEqual(engine.guess_source('Código ciudad o municipio (codificación DANE)'), ('city_code_dane', False))
        self.assertEqual(engine.guess_source('Pago o abono en cuenta no deducible', letters), ('amount', 'N'))
        self.assertEqual(engine.guess_role('Retención en la fuente practicada en renta'), 'withholding')

    def test_cleaner_keeps_enye_and_strips_dv(self):
        rows, alerts, changes = cleaner.clean_rows(
            [{'Tipo documento': '31', 'Número de identificación': '900.123.456-7',
              'Razón social': 'Peña  & Cía. Ltda!', 'Dirección': 'Cra. 7 # 12-30 Of. 201*'}],
            {'Número de identificación': {'col_type': 'id'}})
        self.assertEqual(rows[0]['Número de identificación'], '900123456')
        self.assertEqual(rows[0]['Razón social'], 'PEÑA & CIA. LTDA')
        self.assertEqual(rows[0]['Dirección'], 'CRA. 7 # 12-30 OF. 201')
        self.assertTrue(changes)


@tagged('post_install', '-at_install', 'mag_media')
class TestSpecDiff(BaseCase):

    CONFIG = {
        'code': '1001', 'name': 'Pagos', 'version': '10', 'threshold_amount': 100000, 'threshold_unit': 'cop',
        'concepts': [{'code': '5002', 'name': 'Honorarios'}, {'code': '5003', 'name': 'Comisiones'},
                     {'code': '5101', 'name': 'Otros'}],
        'columns': [{'name': 'Concepto', 'col_type': 'code', 'size': 4, 'required': True},
                    {'name': 'Dirección', 'col_type': 'address', 'size': 200, 'required': False}],
        'rules': [],
    }

    def test_partial_resolution_does_not_remove(self):
        spec = {'code': '1001', 'concepts_complete': False, 'columns_complete': False,
                'concepts': [{'code': '5103', 'name': 'Nuevo concepto', 'article': 'Art. 4'}]}
        changes = spec_diff.diff(spec, self.CONFIG)
        self.assertEqual([(c['change_type'], c['target']) for c in changes], [('concept_new', '5103')])
        self.assertEqual(changes[0]['article'], 'Art. 4')

    def test_complete_list_infers_removal_and_explicit_removal(self):
        spec = {'code': '1001', 'concepts_complete': True,
                'concepts': [{'code': '5002', 'name': 'Honorarios'}, {'code': '5101', 'name': 'Otros'}]}
        types = [(c['change_type'], c['target']) for c in spec_diff.diff(spec, self.CONFIG)]
        self.assertIn(('concept_removed', '5003'), types)
        spec = {'code': '1001', 'concepts_complete': False,
                'concepts': [{'code': '5003', 'name': 'Comisiones', 'action': 'remove', 'article': 'Art. 2'}]}
        changes = spec_diff.diff(spec, self.CONFIG)
        self.assertEqual([(c['change_type'], c['target']) for c in changes], [('concept_removed', '5003')])

    def test_renumbered_threshold_version_rule_and_new_format(self):
        spec = {'code': '1001', 'version': '11', 'threshold_amount': 12, 'threshold_unit': 'uvt',
                'concepts_complete': False,
                'concepts': [{'code': '5104', 'name': 'Comisiones', 'replaces': '5003'}],
                'rules': [{'description': 'Las copropiedades no reportan cuotas de administración', 'article': 'Art. 6'}]}
        types = {c['change_type'] for c in spec_diff.diff(spec, self.CONFIG)}
        self.assertEqual(types, {'version', 'threshold', 'concept_renumbered', 'rule'})
        self.assertEqual(spec_diff.diff({'code': '1647', 'name': 'Ingresos para terceros'}, None)[0]['change_type'],
                         'format_new')

    def test_column_changes(self):
        spec = {'code': '1001', 'columns_complete': True,
                'columns': [{'name': 'Concepto', 'col_type': 'code', 'size': 4, 'required': True},
                            {'name': 'Correo electrónico', 'col_type': 'email', 'size': 100}]}
        types = sorted((c['change_type'], c['target']) for c in spec_diff.diff(spec, self.CONFIG))
        self.assertEqual(types, [('column_new', 'Correo electrónico'), ('column_removed', 'Dirección')])
        self.assertTrue(spec_diff.similar('Dirección del informado', 'Direccion del informado'))
