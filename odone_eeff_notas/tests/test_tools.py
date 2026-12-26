# -*- coding: utf-8 -*-
from odoo.tests import TransactionCase, tagged

from ..models.fs_tools import (
    FormulaError, eval_formula, format_amount, format_percent, formula_names, longest_prefix, match_prefixes,
    parse_prefixes, render_variables, to_number,
)


@tagged('post_install', '-at_install')
class TestFsTools(TransactionCase):

    def test_longest_prefix(self):
        """CA-02: 11050501 takes the 110505 row, not the 1105 one."""
        by_prefix = {'1105': 'caja', '110505': 'caja general', '11': 'disponible'}
        self.assertEqual(longest_prefix('11050501', by_prefix), 'caja general')
        self.assertEqual(longest_prefix('110510', by_prefix), 'caja')
        self.assertEqual(longest_prefix('1110', by_prefix), 'disponible')
        self.assertIsNone(longest_prefix('2205', by_prefix))

    def test_prefixes_with_exclusions(self):
        include, exclude = parse_prefixes('1105, 1110 -111099')
        self.assertEqual((include, exclude), (['1105', '1110'], ['111099']))
        self.assertTrue(match_prefixes('111005', include, exclude))
        self.assertFalse(match_prefixes('11109905', include, exclude))

    def test_formulas(self):
        self.assertEqual(formula_names('-(ESF_CXC − ESF_CXC_prev) × 2 ÷ abs(X)'), {'ESF_CXC', 'ESF_CXC_prev', 'X'})
        self.assertEqual(eval_formula('-(A − A_prev) × 2', {'A': 10, 'A_prev': 4}), -12)
        self.assertEqual(eval_formula('max(A, 0) + round(B)', {'A': -3, 'B': 2.6}), 3)
        self.assertEqual(eval_formula('A / B', {'A': 1, 'B': 0}), 0)
        with self.assertRaises(FormulaError):
            formula_names('A +')
        with self.assertRaises(FormulaError):
            formula_names('__import__')
        with self.assertRaises(FormulaError):
            formula_names('A.__class__')

    def test_format(self):
        """Thousands with dot, negatives in parentheses, zero as '-', scaled without decimals."""
        self.assertEqual(format_amount(918910030), '918.910.030')
        self.assertEqual(format_amount(-1234.5), '(1.235)')
        self.assertEqual(format_amount(0.2), '-')
        self.assertEqual(format_amount(918910030, 1000), '918.910')
        self.assertEqual(format_amount(918910030, 1000000), '919')
        self.assertEqual(format_percent(12.345), '12,3%')
        self.assertEqual(format_percent(-5), '(5,0%)')
        self.assertEqual(render_variables('{empresa} {otra}', {'empresa': 'Od.One'}), 'Od.One {otra}')

    def test_to_number(self):
        self.assertEqual(to_number('1.234.567,89'), 1234567.89)
        self.assertEqual(to_number('(1,234,567.89)'), -1234567.89)
        self.assertEqual(to_number('1.234.567'), 1234567)
        self.assertEqual(to_number(None), 0)
