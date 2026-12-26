# -*- coding: utf-8 -*-
"""Reference series with the expected result of each method (HU-83)."""
import math

from odoo.tests import BaseCase, tagged

from ..tools import forecast_engine as fe


def seasonal_series(periods=36, base=100.0, trend=2.0, amplitude=30.0):
    return [base + trend * i + amplitude * math.sin(2 * math.pi * i / 12) for i in range(periods)]


@tagged('post_install', '-at_install')
class TestForecastEngine(BaseCase):

    def test_stable_methods(self):
        series = [100.0] * 12
        for code in ('moving_average', 'weighted_average', 'moving_median', 'ses', 'holt', 'linear_regression'):
            forecast = fe.run_method(code, series, 3, 12)
            self.assertEqual(len(forecast), 3)
            for value in forecast:
                self.assertAlmostEqual(value, 100.0, delta=0.5, msg=code)

    def test_trend(self):
        series = [10.0 * i for i in range(1, 13)]
        forecast = fe.run_method('linear_regression', series, 2, 12)
        self.assertAlmostEqual(forecast[0], 130.0, places=6)
        self.assertAlmostEqual(forecast[1], 140.0, places=6)
        self.assertGreater(fe.run_method('holt', series, 1, 12)[0], 120.0)

    def test_seasonal_selection(self):
        series = seasonal_series()
        best, ranking = fe.select_method(series, 12, 12, validation_periods=6)
        self.assertIn(best, ('holt_winters_add', 'holt_winters_mul', 'seasonal_index'))
        self.assertEqual(ranking[0]['code'], best)
        self.assertLess(ranking[0]['wape'], 10.0)
        forecast = fe.run_method(best, series, 12, 12)
        # The peak of the season comes back three periods after the cut, as in the history
        self.assertGreater(forecast[3], forecast[9])

    def test_intermittent(self):
        series = [0, 0, 5, 0, 0, 0, 8, 0, 0, 3, 0, 0, 0, 6, 0, 0, 0, 0, 7, 0, 0, 4, 0, 0]
        pattern, adi, __ = fe.classify_pattern(series)
        self.assertEqual(pattern, fe.INTERMITTENT)
        self.assertAlmostEqual(adi, 4.0)
        best, __ = fe.select_method(series, 6, 12)
        self.assertIn(best, ('croston', 'sba', 'tsb', 'moving_median'))
        croston = fe.run_method('croston', series, 1, 12)[0]
        self.assertAlmostEqual(fe.run_method('sba', series, 1, 12)[0], croston * 0.95, places=6)

    def test_no_history(self):
        self.assertEqual(fe.classify_pattern([0, 0, 0])[0], fe.NO_HISTORY)

    def test_outliers_and_level_shift(self):
        flagged, limit = fe.detect_outliers([10, 11, 9, 10, 50, 10, 12, 11, 10, 9, 10, 11], 'iqr', 1.5)
        self.assertEqual(flagged, [4])
        self.assertAlmostEqual(fe.treat_value([10, 11, 9, 10, 50, 10], 4, 'cap', limit), limit)
        self.assertEqual(fe.treat_value([10, 12, 50, 14], 2, 'median', limit), 12)
        # The last three periods hold the new level: not outliers
        flagged, __ = fe.detect_outliers([10, 11, 9, 10, 10, 10, 12, 11, 10, 30, 31, 29], 'std', 3, 3)
        self.assertEqual(flagged, [])

    def test_safety_stock(self):
        # Z(95 %) = 1.645; √(2 · 20² + 100² · 0.5²) = √(800 + 2500) = 57.45
        self.assertAlmostEqual(fe.safety_stock(95, 100, 20, 2, 0.5), 1.6449 * math.sqrt(3300), delta=0.05)
        self.assertEqual(fe.safety_stock(95, 100, 0, 2, 0), 0.0)
        self.assertAlmostEqual(fe.economic_order_quantity(1200, 50, 3), 200.0)
        self.assertAlmostEqual(fe.percentile([10, 20, 30, 40, 50], 80), 42.0)

    def test_interval(self):
        series = seasonal_series()
        forecast = fe.run_method('holt_winters_add', series, 3, 12)
        low, high = fe.forecast_interval(series, forecast, 'holt_winters_add', 12, 0.8)
        for lo, value, hi in zip(low, forecast, high):
            self.assertLessEqual(lo, value)
            self.assertGreaterEqual(hi, value)

    def test_plugin(self):
        @fe.register_method('test_naive', 'Ingenuo (prueba)', patterns=[], min_periods=1)
        def naive(series, horizon, season_length=12):
            return [series[-1]] * horizon
        try:
            self.assertIn(('test_naive', 'Ingenuo (prueba)'), fe.method_selection())
            self.assertEqual(fe.run_method('test_naive', [1.0, 7.0], 2, 12), [7.0, 7.0])
        finally:
            fe.METHODS.pop('test_naive')

