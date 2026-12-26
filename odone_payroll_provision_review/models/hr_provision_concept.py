# -*- coding: utf-8 -*-
from odoo import fields, models

CONCEPT_CODES = [
    ('cesantias', 'Cesantías'),
    ('intereses', 'Intereses sobre cesantías'),
    ('prima', 'Prima de servicios'),
    ('vacaciones', 'Vacaciones'),
    ('indemnizacion', 'Indemnización'),
]


class HrProvisionConcept(models.Model):
    _name = 'hr.provision.concept'
    _description = 'Concepto de provisión'
    _order = 'sequence, id'

    name = fields.Char(string='Nombre', required=True, translate=True)
    code = fields.Selection(CONCEPT_CODES, string='Código', required=True)
    sequence = fields.Integer(string='Secuencia', default=10)
    active = fields.Boolean(string='Activo', default=True)
    provision_code = fields.Char(
        string='Concepto de provisión',
        help='Código del concepto de nómina que provisiona (p. ej. PRV_CES). Vacío si el '
             'concepto no se provisiona en la nómina.')
    payment_codes = fields.Char(
        string='Conceptos de pago',
        help='Códigos de nómina, separados por coma, que pagan y descargan el acumulado.')
    payment_leave_categories = fields.Char(
        string='Ausencias que consumen',
        help='Categorías de ausencia, separadas por coma, cuyas líneas de nómina consumen '
             'el acumulado (vacaciones disfrutadas o en dinero).')
    settlement_codes = fields.Char(
        string='Conceptos de liquidación',
        help='Códigos de nómina, separados por coma, que da la liquidación simulada al '
             'corte. Su suma es la obligación recalculada.')
    formula = fields.Char(string='Fórmula de referencia')
    base_description = fields.Text(string='Base')
    legal_ref = fields.Char(string='Norma')
    includes_transport_aid = fields.Boolean(
        string='Incluye auxilio de transporte',
        help='La base incluye el auxilio de transporte cuando el salario no supera 2 SMMLV.')
    applies_to_integral = fields.Boolean(
        string='Aplica a salario integral',
        help='El salario integral causa este concepto (solo vacaciones).')
    informative = fields.Boolean(
        string='Solo informativo',
        help='Se calcula como pasivo estimado, sin compararlo contra un saldo '
             'provisionado (indemnización, según la política contable).')

    _code_uniq = models.Constraint('UNIQUE (code)', 'El código del concepto de provisión debe ser único.')

    @staticmethod
    def _split(value):
        return [code.strip() for code in (value or '').split(',') if code.strip()]

    def _get_payment_codes(self):
        return self._split(self.payment_codes)

    def _get_settlement_codes(self):
        return self._split(self.settlement_codes)

    def _get_leave_categories(self):
        return self._split(self.payment_leave_categories)
