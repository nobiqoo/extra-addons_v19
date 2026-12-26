# -*- coding: utf-8 -*-
import calendar
from datetime import date, datetime, time, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from .hr import LEAVE_VALID_STATES
from .utils import business_days_between, local_day_bounds_utc

MONTHS = [(str(i), name) for i, name in enumerate(
    ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto',
     'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'], start=1)]
MEDICAL_CLASSES = ('common_illness', 'work_accident', 'occupational_disease')


class HseIndicatorPeriod(models.Model):
    """Indicadores mínimos del SG-SST (Res. 0312 de 2019, art. 30)."""
    _name = 'hse.indicator.period'
    _description = 'Indicadores mínimos del SG-SST'
    _order = 'year desc, month_int desc'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', 'Compañía', required=True,
                                 default=lambda self: self.env.company)
    year = fields.Integer('Año', required=True, default=lambda self: fields.Date.context_today(self).year)
    month = fields.Selection(MONTHS, 'Mes', required=True,
                             default=lambda self: str(fields.Date.context_today(self).month))
    month_int = fields.Integer(compute='_compute_month_int', store=True, string='Mes (número)')
    date_from = fields.Date('Desde', compute='_compute_month_int', store=True)
    date_to = fields.Date('Hasta', compute='_compute_month_int', store=True)

    worker_count = fields.Integer('Trabajadores en el mes',
                                  help='Se propone con los empleados activos al calcular; puede ajustarlo.')
    scheduled_days = fields.Float('Días de trabajo programados en el mes',
                                  help='Se propone como trabajadores × días hábiles del mes; ajústelo si '
                                       'se trabaja en sábados o por turnos.')
    at_count = fields.Integer('Accidentes de trabajo en el mes')
    at_days = fields.Float('Días de incapacidad por AT + días cargados en el mes')
    at_count_year = fields.Integer('AT en el año (acumulado)')
    at_fatal_year = fields.Integer('AT mortales en el año (acumulado)')
    el_cases_year = fields.Integer('Casos de EL (nuevos y antiguos) en el año')
    el_new_cases_year = fields.Integer('Casos nuevos de EL en el año')
    avg_workers_year = fields.Float('Promedio de trabajadores en el año')
    absence_days = fields.Float('Días de ausencia por incapacidad en el mes')

    frequency = fields.Float('Frecuencia de accidentalidad', digits=(16, 2), aggregator='avg',
                             help='(N.º de AT en el mes / N.º de trabajadores en el mes) × 100')
    severity = fields.Float('Severidad de accidentalidad', digits=(16, 2), aggregator='avg',
                            help='((Días de incapacidad por AT + días cargados) / N.º de trabajadores) × 100')
    mortality = fields.Float('Proporción de AT mortales', digits=(16, 2), aggregator='avg',
                             help='(AT mortales en el año / AT en el año) × 100')
    prevalence = fields.Float('Prevalencia de EL', digits=(16, 2), aggregator='avg',
                              help='(Casos nuevos y antiguos de EL en el año / promedio de trabajadores) × 100.000')
    incidence = fields.Float('Incidencia de EL', digits=(16, 2), aggregator='avg',
                             help='(Casos nuevos de EL en el año / promedio de trabajadores) × 100.000')
    absenteeism = fields.Float('Ausentismo por causa médica (%)', digits=(16, 2), aggregator='avg',
                               help='(Días de ausencia por incapacidad laboral o común / días programados) × 100')
    computed_on = fields.Datetime('Calculado el', readonly=True)
    notes = fields.Text('Análisis')

    _period_uniq = models.Constraint('unique(company_id, year, month)', 'Ya existe el periodo para esta compañía.')

    @api.depends('year', 'month')
    def _compute_month_int(self):
        for rec in self:
            m = int(rec.month or 1)
            rec.month_int = m
            if rec.year:
                rec.date_from = date(rec.year, m, 1)
                rec.date_to = date(rec.year, m, calendar.monthrange(rec.year, m)[1])
            else:
                rec.date_from = rec.date_to = False

    @api.depends('year', 'month')
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = '%s-%02d' % (rec.year, int(rec.month or 0)) if rec.year else ''

    def _dt(self, day, end=False):
        return datetime.combine(day, time.max if end else time.min)

    def _hse_medical_absence_days(self):
        """Días calendario de incapacidad (MEDICAL_CLASSES) que caen dentro del periodo."""
        self.ensure_one()
        leaves = self.env['hr.leave'].sudo().search([
            ('company_id', '=', self.company_id.id), ('state', 'in', LEAVE_VALID_STATES),
            ('leave_type_id.hse_absence_class', 'in', MEDICAL_CLASSES),
            ('date_start', '<=', self.date_to), ('date_end', '>=', self.date_from),
        ])
        absence_days = 0
        for leave in leaves:
            absence_days += (min(leave.date_end, self.date_to) - max(leave.date_start, self.date_from)).days + 1
        return float(absence_days)

    def action_compute(self):
        Incident = self.env['safety.incident'].sudo()
        for rec in self:
            company = rec.company_id
            year_start = date(rec.year, 1, 1)
            if not rec.worker_count:
                rec.worker_count = self.env['hr.employee'].sudo().search_count([('company_id', '=', company.id)])
            if not rec.scheduled_days:
                rec.scheduled_days = rec.worker_count * business_days_between(
                    self.env, company, rec.date_from, rec.date_to)

            base = [('company_id', '=', company.id), ('state', '!=', 'cancelled'),
                    ('hse_event_class', '=', 'work_accident')]
            m_start, m_end = local_day_bounds_utc(company, rec.date_from, rec.date_to)
            y_start, _y_end = local_day_bounds_utc(company, year_start, rec.date_to)
            month_at = Incident.search(base + [('date', '>=', m_start), ('date', '<=', m_end)])
            year_at = Incident.search(base + [('date', '>=', y_start), ('date', '<=', m_end)])
            el_base = [('company_id', '=', company.id), ('state', '!=', 'cancelled'),
                       ('hse_event_class', '=', 'occupational_disease'),
                       ('hse_el_status', '=', 'occupational'),
                       ('hse_el_qualification_date', '<=', rec.date_to)]
            el_all = Incident.search(el_base)
            el_new = el_all.filtered(lambda i: i.hse_el_qualification_date >= year_start)
            # Casos antiguos: solo trabajadores que siguen vinculados
            el_cases = el_new | el_all.filtered(lambda i: i.hse_employee_id.active)

            same_year = self.search([('company_id', '=', company.id), ('year', '=', rec.year),
                                     ('month_int', '<=', rec.month_int), ('worker_count', '>', 0)])
            counts = same_year.mapped('worker_count')
            if rec.worker_count and rec not in same_year:
                counts.append(rec.worker_count)
            avg_workers = sum(counts) / len(counts) if counts else 0.0

            absence_days = rec._hse_medical_absence_days()

            at_days = sum(month_at.mapped('hse_incapacity_days')) + sum(month_at.mapped('hse_charged_days'))
            workers = rec.worker_count
            rec.write({
                'at_count': len(month_at),
                'at_days': at_days,
                'at_count_year': len(year_at),
                'at_fatal_year': len(year_at.filtered(lambda i: i.hse_at_severity == 'fatal')),
                'el_cases_year': len(el_cases),
                'el_new_cases_year': len(el_new),
                'avg_workers_year': avg_workers,
                'absence_days': absence_days,
                'frequency': len(month_at) / workers * 100 if workers else 0.0,
                'severity': at_days / workers * 100 if workers else 0.0,
                'mortality': len(year_at.filtered(lambda i: i.hse_at_severity == 'fatal')) / len(year_at) * 100
                if year_at else 0.0,
                'prevalence': len(el_cases) / avg_workers * 100000 if avg_workers else 0.0,
                'incidence': len(el_new) / avg_workers * 100000 if avg_workers else 0.0,
                'absenteeism': absence_days / rec.scheduled_days * 100 if rec.scheduled_days else 0.0,
                'computed_on': fields.Datetime.now(),
            })

    def action_recompute_defaults(self):
        self.write({'worker_count': 0, 'scheduled_days': 0})
        self.action_compute()

    @api.model
    def _cron_compute_previous_month(self):
        today = fields.Date.context_today(self)
        prev = today.replace(day=1) - timedelta(days=1)
        for company in self.env['res.company'].search([]):
            period = self.search([('company_id', '=', company.id), ('year', '=', prev.year),
                                  ('month', '=', str(prev.month))], limit=1)
            if not period:
                period = self.create({'company_id': company.id, 'year': prev.year, 'month': str(prev.month)})
            period.action_compute()
