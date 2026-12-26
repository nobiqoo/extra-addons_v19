from datetime import date

from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestHseqHoliday(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Holiday = cls.env['hseq.holiday']
        cls.Holiday._generate_colombia_holidays([2026, 2027])

    def test_colombia_holidays_2026(self):
        """Los 18 festivos oficiales de 2026."""
        expected = {
            date(2026, 1, 1), date(2026, 1, 12), date(2026, 3, 23), date(2026, 4, 2),
            date(2026, 4, 3), date(2026, 5, 1), date(2026, 5, 18), date(2026, 6, 8),
            date(2026, 6, 15), date(2026, 6, 29), date(2026, 7, 20), date(2026, 8, 7),
            date(2026, 8, 17), date(2026, 10, 12), date(2026, 11, 2), date(2026, 11, 16),
            date(2026, 12, 8), date(2026, 12, 25),
        }
        holidays = set(self.Holiday.search([('year', '=', 2026)]).mapped('date'))
        self.assertEqual(holidays, expected)

    def test_generate_is_idempotent(self):
        created = self.Holiday._generate_colombia_holidays([2026])
        self.assertFalse(created)
        self.assertEqual(self.Holiday.search_count([('year', '=', 2026)]), 18)

    def test_add_business_days(self):
        # Viernes 6 nov 2026 + 2 hábiles: lunes 9 y martes 10
        self.assertEqual(self.Holiday.add_business_days(date(2026, 11, 6), 2), date(2026, 11, 10))
        # Viernes 13 nov + 2 hábiles: el lunes 16 es festivo (Independencia de Cartagena)
        self.assertEqual(self.Holiday.add_business_days(date(2026, 11, 13), 2), date(2026, 11, 18))
        # Miércoles 1 abr + 1 hábil: jueves y viernes santos -> lunes 6
        self.assertEqual(self.Holiday.add_business_days(date(2026, 4, 1), 1), date(2026, 4, 6))
        # Restar
        self.assertEqual(self.Holiday.add_business_days(date(2026, 11, 18), -2), date(2026, 11, 13))
        self.assertEqual(self.Holiday.add_business_days(date(2026, 11, 18), 0), date(2026, 11, 18))

    def test_business_days_between(self):
        # Noviembre 2026: 21 días de lunes a viernes menos 2 festivos (2 y 16)
        self.assertEqual(self.Holiday.business_days_between(date(2026, 10, 31), date(2026, 11, 30)), 19)
        self.assertEqual(self.Holiday.business_days_between(date(2026, 11, 30), date(2026, 10, 31)), -19)

    def test_add_days_calendar(self):
        self.assertEqual(self.Holiday.add_days(date(2026, 11, 13), 15, 'calendar'), date(2026, 11, 28))
        self.assertTrue(self.Holiday.is_business_day(date(2026, 11, 17)))
        self.assertFalse(self.Holiday.is_business_day(date(2026, 11, 16)))
