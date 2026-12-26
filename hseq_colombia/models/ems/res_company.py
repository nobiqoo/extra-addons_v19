# -*- coding: utf-8 -*-
from datetime import datetime, time

from dateutil.relativedelta import relativedelta

from odoo import fields, models

# Categorías de generador de residuos peligrosos por promedio mensual de los últimos seis meses
# (Decreto 1076 de 2015, art. 2.2.6.1.6.2, que compila el Decreto 4741 de 2005).
GENERATOR_CATEGORIES = [
    ('none', 'Menos de 10 kg/mes (no requiere inscripción)'),
    ('small', 'Pequeño generador (10 a menos de 100 kg/mes)'),
    ('medium', 'Mediano generador (100 a menos de 1.000 kg/mes)'),
    ('large', 'Gran generador (1.000 kg/mes o más)'),
]


def generator_category(avg_kg):
    if avg_kg >= 1000:
        return 'large'
    if avg_kg >= 100:
        return 'medium'
    if avg_kg >= 10:
        return 'small'
    return 'none'


class ResCompany(models.Model):
    _inherit = 'res.company'

    ems_manager_id = fields.Many2one('res.users', 'Responsable del SGA (ISO 14001)')
    ems_scope = fields.Text('Alcance del SGA (4.3)')
    ems_significance_threshold = fields.Integer(
        'Puntaje desde el que un aspecto es significativo', default=30,
        help='Frecuencia (1–5) × severidad (1–5) × alcance (1–3). Los aspectos con requisito legal o queja '
             'de partes interesadas son significativos sin importar el puntaje.')
    ems_respel_registration = fields.Char('N.º de inscripción como generador de RESPEL')
    ems_respel_authority_id = fields.Many2one('res.partner', 'Autoridad ambiental competente')
    ems_respel_monthly_avg = fields.Float('Promedio mensual de RESPEL (kg, últimos 6 meses)',
                                          compute='_compute_ems_respel')
    ems_generator_category = fields.Selection(GENERATOR_CATEGORIES, 'Categoría de generador',
                                              compute='_compute_ems_respel')

    def _compute_ems_respel(self):
        Waste = self.env['ems.waste.record'].sudo()
        today = fields.Date.context_today(self)
        start = today.replace(day=1) - relativedelta(months=6)
        end = today.replace(day=1) - relativedelta(days=1)
        for company in self:
            data = Waste._read_group([('company_id', '=', company.id), ('hazardous', '=', True),
                                      ('date', '>=', start), ('date', '<=', end)], [], ['quantity_kg:sum'])
            avg = (data[0][0] or 0.0) / 6
            company.ems_respel_monthly_avg = avg
            company.ems_generator_category = generator_category(avg)
