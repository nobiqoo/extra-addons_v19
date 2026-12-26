from datetime import date, timedelta

from dateutil.easter import easter

from odoo import _, api, fields, models


class HseqHoliday(models.Model):
    _name = 'hseq.holiday'
    _description = 'Festivo (calendario hábil HSEQ)'
    _order = 'date'

    name = fields.Char(string='Festivo', required=True)
    date = fields.Date(string='Fecha', required=True, index=True)
    year = fields.Integer(string='Año', compute='_compute_year', store=True)

    _date_unique = models.Constraint(
        'unique(date)',
        'Ya existe un festivo en esa fecha.',
    )

    @api.depends('date')
    def _compute_year(self):
        for holiday in self:
            holiday.year = holiday.date.year if holiday.date else 0

    # ------------------------------------------------------------------
    # Festivos de Colombia (Ley 51 de 1983)
    # ------------------------------------------------------------------
    @api.model
    def _colombia_holidays(self, year):
        """Devuelve [(fecha, nombre)] de los festivos de Colombia del año."""
        def next_monday(day):
            return day + timedelta(days=(7 - day.weekday()) % 7)

        easter_sunday = easter(year)
        fixed = [
            (date(year, 1, 1), _('Año Nuevo')),
            (date(year, 5, 1), _('Día del Trabajo')),
            (date(year, 7, 20), _('Día de la Independencia')),
            (date(year, 8, 7), _('Batalla de Boyacá')),
            (date(year, 12, 8), _('Inmaculada Concepción')),
            (date(year, 12, 25), _('Navidad')),
            (easter_sunday - timedelta(days=3), _('Jueves Santo')),
            (easter_sunday - timedelta(days=2), _('Viernes Santo')),
        ]
        # Se trasladan al lunes siguiente (Ley Emiliani)
        moved = [
            (date(year, 1, 6), _('Día de los Reyes Magos')),
            (date(year, 3, 19), _('Día de San José')),
            (date(year, 6, 29), _('San Pedro y San Pablo')),
            (date(year, 8, 15), _('Asunción de la Virgen')),
            (date(year, 10, 12), _('Día de la Raza')),
            (date(year, 11, 1), _('Todos los Santos')),
            (date(year, 11, 11), _('Independencia de Cartagena')),
            (easter_sunday + timedelta(days=39), _('Ascensión del Señor')),
            (easter_sunday + timedelta(days=60), _('Corpus Christi')),
            (easter_sunday + timedelta(days=68), _('Sagrado Corazón')),
        ]
        holidays = fixed + [(next_monday(day), name) for day, name in moved]
        return sorted(holidays)

    @api.model
    def _generate_colombia_holidays(self, years=None):
        """Crea los festivos que falten. Sin años, el actual y el siguiente."""
        if not years:
            today = fields.Date.context_today(self)
            years = [today.year, today.year + 1]
        existing = set(self.search([('year', 'in', list(years))]).mapped('date'))
        vals_list = []
        for year in years:
            for day, name in self._colombia_holidays(year):
                if day not in existing:
                    existing.add(day)
                    vals_list.append({'date': day, 'name': name})
        return self.create(vals_list)

    @api.model
    def _cron_generate_holidays(self):
        self._generate_colombia_holidays()

    # ------------------------------------------------------------------
    # Días hábiles: lunes a viernes, sin festivos
    # ------------------------------------------------------------------
    @api.model
    def _holiday_set(self, date_from, date_to):
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        return set(self.search([
            ('date', '>=', date_from), ('date', '<=', date_to),
        ]).mapped('date'))

    @api.model
    def is_business_day(self, day):
        day = fields.Date.to_date(day)
        return day.weekday() < 5 and not self.search_count([('date', '=', day)])

    @api.model
    def add_business_days(self, start, days):
        """Fecha que resulta de sumar (o restar) `days` días hábiles a `start`.

        El día de inicio no cuenta: un evento del viernes con plazo de 2 días
        hábiles vence el martes siguiente (si no hay festivos).
        """
        start = fields.Date.to_date(start)
        if not days:
            return start
        step = 1 if days > 0 else -1
        # Margen holgado para traer los festivos de una sola consulta
        span = abs(days) * 2 + 15
        holidays = self._holiday_set(start, start + timedelta(days=span * step))
        current, remaining = start, abs(days)
        while remaining:
            current += timedelta(days=step)
            if current.weekday() < 5 and current not in holidays:
                remaining -= 1
        return current

    @api.model
    def business_days_between(self, date_from, date_to):
        """Días hábiles en el intervalo (date_from, date_to]."""
        date_from = fields.Date.to_date(date_from)
        date_to = fields.Date.to_date(date_to)
        sign = 1
        if date_from > date_to:
            date_from, date_to, sign = date_to, date_from, -1
        holidays = self._holiday_set(date_from, date_to)
        count, current = 0, date_from
        while current < date_to:
            current += timedelta(days=1)
            if current.weekday() < 5 and current not in holidays:
                count += 1
        return count * sign

    @api.model
    def add_days(self, start, days, day_type='business'):
        """Suma días hábiles o calendario según `day_type`."""
        start = fields.Date.to_date(start)
        if day_type == 'calendar':
            return start + timedelta(days=days)
        return self.add_business_days(start, days)
