# -*- coding: utf-8 -*-
import unicodedata

from odoo import api, fields, models
from odoo.exceptions import ValidationError

POLICY_CONCEPTS = [
    ('meal_daily', 'Alimentación diaria'),
    ('hotel_night', 'Hotel por noche'),
    ('taxi_zone', 'Taxis y transporte urbano'),
]

LEGALIZATION_MODES = [
    ('business_days', 'Días hábiles después del regreso'),
    ('month_cut', 'Corte el día 1 de cada mes'),
]


def normalize_city(city):
    """Ciudad en minúsculas, sin tildes ni espacios sobrantes, para comparar."""
    city = unicodedata.normalize('NFKD', (city or '').strip().lower())
    return ''.join(c for c in city if not unicodedata.combining(c))


class SafraTravelPolicy(models.Model):
    _name = 'safra.travel.policy'
    _description = 'Política de viajes'
    _inherit = ['mail.thread']
    _order = 'date_from desc, id desc'

    name = fields.Char(string='Nombre', required=True, tracking=True)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True,
        default=lambda self: self.env.company)
    currency_id = fields.Many2one(related='company_id.currency_id')
    date_from = fields.Date(string='Vigente desde', required=True, tracking=True)
    date_to = fields.Date(
        string='Vigente hasta', tracking=True,
        help='Vacío: vigente hasta que se cree una nueva política.')

    fuel_km_rate = fields.Monetary(
        string='Combustible por km', default=600, tracking=True,
        help='Valor por kilómetro, ida y vuelta, entre la zona de salida y el destino.')
    fuel_trip_cap = fields.Monetary(
        string='Tope de combustible por viaje', default=250000, tracking=True)
    no_invoice_max = fields.Monetary(
        string='Gasto máximo sin factura electrónica', default=10000, tracking=True,
        help='Los gastos por debajo de este valor se aceptan sin factura electrónica, '
             'siempre que el total del día no supere el tope.')
    ticket_notice_days = fields.Integer(
        string='Anticipación para tiquetes y hotel (días)', default=7, tracking=True)
    advance_notice_days = fields.Integer(
        string='Anticipación para anticipos (días)', default=7, tracking=True)
    legalization_mode = fields.Selection(
        LEGALIZATION_MODES, string='Plazo de legalización', required=True,
        default='business_days', tracking=True,
        help='Se puede cambiar por equipo de ventas.')
    legalization_days = fields.Integer(
        string='Días hábiles para legalizar', default=3, tracking=True)
    approval_reminder_days = fields.Integer(
        string='Recordar a aprobadores tras (días hábiles)', default=2, tracking=True)
    billing_info = fields.Html(
        string='Datos de facturación para el viajero',
        help='Se muestran en el viaje para que el viajero pida las facturas a nombre de la empresa.')
    line_ids = fields.One2many(
        'safra.travel.policy.line', 'policy_id', string='Topes', copy=True)

    @api.constrains('date_from', 'date_to', 'company_id', 'active')
    def _check_overlap(self):
        for policy in self.filtered('active'):
            if policy.date_to and policy.date_to < policy.date_from:
                raise ValidationError(self.env._('La fecha final no puede ser anterior a la inicial.'))
            domain = [
                ('id', '!=', policy.id),
                ('company_id', '=', policy.company_id.id),
                '|', ('date_to', '=', False), ('date_to', '>=', policy.date_from),
            ]
            if policy.date_to:
                domain.append(('date_from', '<=', policy.date_to))
            if self.search_count(domain):
                raise ValidationError(self.env._(
                    'La vigencia de "%s" se cruza con otra política de la misma compañía. '
                    'Cierre la anterior con una fecha "Vigente hasta".', policy.name))

    @api.model
    def _get_policy(self, date=None, company=None):
        date = date or fields.Date.context_today(self)
        company = company or self.env.company
        return self.sudo().search([
            ('company_id', '=', company.id),
            ('date_from', '<=', date),
            '|', ('date_to', '=', False), ('date_to', '>=', date),
        ], order='date_from desc', limit=1)

    def _get_line(self, concept, job=None, city=None):
        """Tope más específico para el concepto: cargo y ciudad, luego cargo,
        luego ciudad y por último el general."""
        self.ensure_one()
        city = normalize_city(city)
        best, best_score = self.env['safra.travel.policy.line'], -1
        for line in self.line_ids.filtered(lambda l: l.concept == concept):
            if line.job_id and line.job_id != job:
                continue
            if line.city and normalize_city(line.city) != city:
                continue
            score = (2 if line.job_id else 0) + (1 if line.city else 0)
            if score > best_score:
                best, best_score = line, score
        return best


class SafraTravelPolicyLine(models.Model):
    _name = 'safra.travel.policy.line'
    _description = 'Tope de la política de viajes'
    _order = 'concept, job_id, city'

    policy_id = fields.Many2one(
        'safra.travel.policy', required=True, ondelete='cascade', index=True)
    currency_id = fields.Many2one(related='policy_id.currency_id')
    concept = fields.Selection(POLICY_CONCEPTS, string='Concepto', required=True)
    job_id = fields.Many2one(
        'hr.job', string='Cargo', help='Vacío: aplica a todos los cargos.')
    city = fields.Char(
        string='Ciudad o zona', help='Vacío: aplica a todas las ciudades.')
    amount_min = fields.Monetary(string='Valor mínimo')
    amount = fields.Monetary(string='Tope', required=True)
    note = fields.Char(string='Observación')
