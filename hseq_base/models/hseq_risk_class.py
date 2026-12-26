from odoo import fields, models


class HseqRiskClass(models.Model):
    _name = 'hseq.risk.class'
    _description = 'Clase de riesgo ARL'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    code = fields.Char(string='Clase', required=True)
    name = fields.Char(string='Nivel de riesgo', required=True)
    rate = fields.Float(string='Tarifa (%)', digits=(6, 3),
                        help='Cotización a la ARL como porcentaje del IBC (Decreto 1772 de 1994).')
    description = fields.Text(string='Actividades típicas')
    active = fields.Boolean(default=True)

    _code_unique = models.Constraint(
        'unique(code)',
        'La clase de riesgo ya existe.',
    )

    def _compute_display_name(self):
        for risk_class in self:
            risk_class.display_name = f'{risk_class.code} - {risk_class.name}'
