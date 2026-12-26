# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged

from ..models.ai_agent import extract_numbers, unverified_numbers
from ..models.gf_tools import compute_zone, fmt_money, fmt_value, irr, npv, payback


@tagged('post_install', '-at_install')
class TestTools(TransactionCase):

    def test_financial_math(self):
        flows = [-1000.0, 300.0, 400.0, 500.0, 200.0]
        self.assertAlmostEqual(npv(0.0, flows), 400.0)
        rate = irr(flows)
        self.assertAlmostEqual(npv(rate, flows), 0.0, places=4)
        self.assertAlmostEqual(payback(flows), 2.6, places=6)
        self.assertGreater(payback(flows, 0.1), payback(flows))
        self.assertIsNone(irr([100.0, 50.0]))

    def test_zones(self):
        self.assertEqual(compute_zone(1.6, 'higher', 1.5, 1.0), 'sana')
        self.assertEqual(compute_zone(1.2, 'higher', 1.5, 1.0), 'atencion')
        self.assertEqual(compute_zone(0.9, 'higher', 1.5, 1.0), 'riesgo')
        self.assertEqual(compute_zone(50, 'lower', 60, 75), 'sana')
        self.assertEqual(compute_zone(80, 'lower', 60, 75), 'riesgo')
        self.assertEqual(compute_zone(None, 'lower', 60, 75), 'sin_dato')

    def test_format(self):
        self.assertEqual(fmt_money(1234567.4), '$ 1.234.567')
        self.assertEqual(fmt_money(-12345678, short=True), '-$ 12,3 M')
        self.assertEqual(fmt_value(15.25, 'pct'), '15,2 %')

    def test_validator(self):
        tools = [{'ventas': 1234567890.0, 'margen': 0.3512, 'dias': 47.6, 'texto': '$ 98,7 M'}]
        ok = "Las ventas fueron $ 1.234.567.890 (1.234,6 millones), margen de 35,1 %, cartera de 48 días y 98,7 M."
        self.assertEqual(unverified_numbers(ok, tools), [])
        bad = "Las ventas fueron $ 1.500.000.000 y en 3 meses subirán."
        self.assertEqual(unverified_numbers(bad, tools), ['1.500.000.000'])
        self.assertTrue(extract_numbers('12,5 %'))
