# -*- coding: utf-8 -*-
"""Pruebas de la librería pura (no requieren Odoo):  python3 tests/test_pila_rules.py"""
import os
import sys
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
pkg = types.ModuleType('lib')
pkg.__path__ = [os.path.join(ROOT, 'lib')]
sys.modules['lib'] = pkg
sys.path.insert(0, HERE)

from lib import pila_rules, pila_xlsx  # noqa: E402
import sample_dataset  # noqa: E402


class TestPilaRules(unittest.TestCase):

    def setUp(self):
        self.ds = sample_dataset.build()

    def codes(self, findings, cid=None):
        return {f['rule_code'] for f in findings if cid is None or f['contract_id'] == cid}

    def test_rounding(self):
        self.assertEqual(pila_rules.ceil100(2320000 * 0.00522), 12200)
        self.assertEqual(pila_rules.ceil100(2320000 * 0.16), 371200)
        self.assertEqual(pila_rules.ceil100(0), 0)

    def test_fsp_legal(self):
        s = 1423500
        self.assertEqual(pila_rules.fsp_legal_rate(3.9 * s, s), 0)
        self.assertEqual(pila_rules.fsp_legal_rate(4 * s, s), 1.0)
        self.assertEqual(pila_rules.fsp_legal_rate(16.5 * s, s), 1.2)
        self.assertEqual(pila_rules.fsp_legal_rate(25 * s, s), 2.0)

    def test_screenshot_line_is_clean(self):
        findings, _calc = pila_rules.run_review(self.ds)
        bad = {f['rule_code'] for f in findings if f['contract_id'] == 1 and f['severity'] == 'error'}
        self.assertFalse(bad, 'La línea de la captura (Ana) no debe tener errores: %s' % bad)

    def test_detects_expected_errors(self):
        findings, _calc = pila_rules.run_review(self.ds)
        self.assertIn('F01', self.codes(findings))                 # omisión
        self.assertIn('I03', self.codes(findings, 2))              # regla del 40 %
        self.assertIn('N05', self.codes(findings, 2))              # VST por exceso no salarial
        self.assertIn('N01', self.codes(findings, 3))              # ingreso sin ING
        self.assertIn('T03', self.codes(findings, 3))              # ARL fuera de rango
        self.assertIn('F05', self.codes(findings))                 # tabla FSP configurada distinta a la ley

    def test_rule_without_norm_is_not_executed(self):
        findings, _ = pila_rules.run_review(self.ds, {'N01': {'active': False}})
        self.assertNotIn('N01', self.codes(findings))

    def test_norm_text_comes_from_config(self):
        findings, _ = pila_rules.run_review(self.ds, {'T03': {'norm_text': 'NORMA DE PRUEBA', 'norm_codes': ['X']}})
        t03 = [f for f in findings if f['rule_code'] == 'T03'][0]
        self.assertEqual(t03['norm'], 'NORMA DE PRUEBA')

    def test_versioned_parameters(self):
        ds = self.ds
        ds['params']['arl_table'] = {'1': (0.348, 1.0, 1.2)}   # tabla hipotética nueva
        findings, _ = pila_rules.run_review(ds)
        self.assertNotIn('T03', self.codes(findings, 3))

    def test_apprentice_and_unpaid_skip_deduction_cross(self):
        ds = self.ds
        # Aprendiz: la salud la paga toda el empleador, no hay descuento en nómina que cruzar
        ds['contracts'][3]['fiscal_type'] = '12'
        # Nómina sin pagar: F03 ya lo advierte, los descuentos aún no son finales
        ds['contracts'][2]['payroll']['has_unpaid'] = True
        ds['contracts'][2]['payroll']['deductions'] = {}
        findings, _ = pila_rules.run_review(ds)
        for cid in (2, 3):
            self.assertFalse({'C02', 'C03', 'C04'} & self.codes(findings, cid))

    def test_ccf_base_ignores_lines_without_rate(self):
        findings, _ = pila_rules.run_review(self.ds)
        self.assertNotIn('I08', self.codes(findings, 1))

    def test_excel_builds(self):
        findings, calc = pila_rules.run_review(self.ds)
        data = pila_xlsx.build_xlsx(self.ds, findings, calc, ai={'summary': 'ok'})
        self.assertTrue(data.startswith(b'PK'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
