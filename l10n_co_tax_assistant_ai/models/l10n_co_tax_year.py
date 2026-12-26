# -*- coding: utf-8 -*-
"""
Values that change every year or month and do not come from the books: UVT, minimum
penalty, periodicity thresholds, default interest rate and the due date calendar.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_round

from .l10n_co_tax_form import FORM_TYPES

PERIODICITIES = [
    ('monthly', 'Mensual'),
    ('bimonthly', 'Bimestral'),
    ('four_monthly', 'Cuatrimestral'),
    ('annual', 'Anual'),
]
# Months covered by each period number, per periodicity
PERIOD_MONTHS = {'monthly': 1, 'bimonthly': 2, 'four_monthly': 4, 'annual': 12}


class L10nCoTaxYear(models.Model):
    _name = 'l10n_co.tax.year'
    _description = 'Valores tributarios del año'
    _order = 'year desc'
    _rec_name = 'year'

    _year_uniq = models.Constraint('UNIQUE(year)', 'Ya existen valores para ese año.')

    year = fields.Integer('Año', required=True)
    uvt = fields.Float('UVT', required=True, digits=(16, 0), help='Valor en pesos de la Unidad de Valor Tributario.')
    uvt_norm = fields.Char('Norma de la UVT', help='Resolución de la DIAN que fija la UVT del año.')
    min_penalty_uvt = fields.Float(
        'Sanción mínima (UVT)', default=10.0, help='Art. 639 del Estatuto Tributario.')
    min_penalty_amount = fields.Float(
        'Sanción mínima', compute='_compute_min_penalty_amount', digits=(16, 0),
        help='Redondeada al múltiplo de mil más cercano, como la publica la DIAN.')
    iva_bimonthly_uvt = fields.Float(
        'IVA bimestral desde (UVT)', default=92000.0,
        help='Art. 600 E.T.: los responsables con ingresos brutos del año anterior iguales o '
             'superiores a este valor, y los grandes contribuyentes, declaran IVA bimestral.')
    ica_bogota_bimonthly_uvt = fields.Float(
        'ICA Bogotá bimestral desde (UVT)', default=391.0,
        help='Si el impuesto a cargo del año anterior supera este valor, el ICA de Bogotá es '
             'bimestral; si no, anual.')
    note = fields.Text('Notas')

    @api.depends('uvt', 'min_penalty_uvt')
    def _compute_min_penalty_amount(self):
        for year in self:
            year.min_penalty_amount = float_round(year.uvt * year.min_penalty_uvt, precision_rounding=1000)

    @api.constrains('uvt')
    def _check_uvt(self):
        if any(year.uvt <= 0 for year in self):
            raise ValidationError(_('La UVT debe ser mayor que cero.'))

    @api.model
    def _get_year(self, year, raise_if_missing=True):
        values = self.search([('year', '=', year)], limit=1)
        if not values and raise_if_missing:
            raise UserError(_(
                'Faltan los valores tributarios del año %(year)s (UVT, sanción mínima). '
                'Regístrelos en Asistente de impuestos IA › Configuración › Valores anuales.',
                year=year))
        return values

    @api.model
    def _uvt_to_amount(self, uvt, date):
        """Pesos of ``uvt`` UVT with the UVT in force on ``date``, rounded to the peso."""
        return float_round(uvt * self._get_year(date.year).uvt, precision_rounding=1)


class L10nCoTaxInterestRate(models.Model):
    _name = 'l10n_co.tax.interest.rate'
    _description = 'Tasa de interés moratorio'
    _order = 'date_from desc'

    date_from = fields.Date('Desde', required=True)
    date_to = fields.Date('Hasta', required=True)
    rate = fields.Float(
        'Tasa efectiva anual (%)', required=True, digits=(16, 2),
        help='Art. 635 E.T.: tasa de usura vigente menos dos puntos, que certifica la '
             'Superintendencia Financiera y publica la DIAN.')
    norm = fields.Char('Fuente', help='Resolución o comunicado que publica la tasa.')

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for rate in self:
            if rate.date_to < rate.date_from:
                raise ValidationError(_('La fecha final de la tasa no puede ser anterior a la inicial.'))
            overlap = self.search_count([
                ('id', '!=', rate.id),
                ('date_from', '<=', rate.date_to),
                ('date_to', '>=', rate.date_from),
            ])
            if overlap:
                raise ValidationError(_('Las vigencias de las tasas de interés no se pueden cruzar.'))

    @api.model
    def _get_rate(self, date):
        return self.search([('date_from', '<=', date), ('date_to', '>=', date)], limit=1)


class L10nCoTaxDueDate(models.Model):
    _name = 'l10n_co.tax.due.date'
    _description = 'Vencimiento de declaración'
    _order = 'date_due, form_type, digit_from'

    year = fields.Integer('Año gravable', required=True, index=True)
    form_type = fields.Selection(FORM_TYPES, 'Declaración', required=True)
    periodicity = fields.Selection(PERIODICITIES, 'Periodicidad', required=True)
    period = fields.Integer(
        'Periodo', required=True, default=1,
        help='Número del mes, bimestre o cuatrimestre del año gravable. 1 si es anual.')
    city_id = fields.Many2one(
        'res.city', 'Municipio', help='Solo para ICA y ReteICA. Vacío para declaraciones de la DIAN.')
    digit_from = fields.Integer('Último dígito del NIT desde', default=0)
    digit_to = fields.Integer('Último dígito del NIT hasta', default=9)
    date_due = fields.Date('Vence', required=True)
    norm = fields.Char('Norma', help='Decreto o resolución que fija el calendario.')

    @api.constrains('digit_from', 'digit_to', 'period', 'periodicity')
    def _check_values(self):
        for due in self:
            if not 0 <= due.digit_from <= due.digit_to <= 9:
                raise ValidationError(_('Los dígitos del NIT van de 0 a 9 y el inicial no puede ser mayor que el final.'))
            if not 1 <= due.period <= 12 // PERIOD_MONTHS[due.periodicity]:
                raise ValidationError(_('El periodo %(period)s no existe en esa periodicidad.', period=due.period))

    @api.depends('form_type', 'year', 'period', 'periodicity', 'city_id', 'digit_from', 'digit_to')
    def _compute_display_name(self):
        periodicities = dict(PERIODICITIES)
        forms = dict(FORM_TYPES)
        for due in self:
            name = '%s %s-%s (%s)' % (forms[due.form_type], due.year, due.period, periodicities[due.periodicity])
            if due.city_id:
                name += ' · %s' % due.city_id.name
            if (due.digit_from, due.digit_to) != (0, 9):
                name += _(' · NIT %(start)s-%(end)s', start=due.digit_from, end=due.digit_to)
            due.display_name = name

    @api.model
    def _get_due_date(self, form_type, year, periodicity, period, vat, city=None):
        """Due date for the company whose NIT is ``vat`` (without check digit)."""
        digits = ''.join(ch for ch in (vat or '') if ch.isdigit())
        last_digit = int(digits[-1]) if digits else 0
        due = self.search([
            ('form_type', '=', form_type),
            ('year', '=', year),
            ('periodicity', '=', periodicity),
            ('period', '=', period),
            ('city_id', '=', city.id if city else False),
            ('digit_from', '<=', last_digit),
            ('digit_to', '>=', last_digit),
        ], limit=1)
        return due.date_due
