# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import safe_eval

from .gf_tools import UNITS

KPI_CATEGORIES = [
    ('liquidez', 'Liquidez'),
    ('rentabilidad', 'Rentabilidad'),
    ('endeudamiento', 'Endeudamiento'),
    ('gestion', 'Gestión'),
    ('valoracion', 'Valoración'),
    ('riesgo', 'Riesgo'),
    ('clientes', 'Clientes'),
    ('procesos', 'Procesos internos'),
    ('aprendizaje', 'Aprendizaje y crecimiento'),
    ('personalizado', 'Personalizado'),
]
BSC_PERSPECTIVES = [
    ('financiera', 'Financiera'),
    ('clientes', 'Clientes'),
    ('procesos', 'Procesos internos'),
    ('aprendizaje', 'Aprendizaje y crecimiento'),
]
CHART_TYPES = [
    ('line', 'Línea 24 meses'),
    ('bar', 'Barras mensuales'),
    ('gauge', 'Velocímetro con zonas'),
    ('area', 'Área'),
]


class GfKpi(models.Model):
    _name = 'gf.kpi'
    _description = 'Indicador financiero'
    _order = 'category, sequence, id'

    name = fields.Char(string='Indicador', required=True, translate=True)
    code = fields.Char(string='Código', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    category = fields.Selection(KPI_CATEGORIES, string='Categoría', required=True)
    bsc_perspective = fields.Selection(BSC_PERSPECTIVES, string='Perspectiva BSC',
                                       help='Si se indica, el indicador entra al Balanced Scorecard.')
    compute_type = fields.Selection([('formula', 'Fórmula'), ('method', 'Cálculo del motor')],
                                    string='Tipo de cálculo', default='formula', required=True)
    formula = fields.Char(string='Fórmula',
                          help='Expresión sobre las variables del motor (ventas, utilidad_neta, activo_corriente, '
                               'ventas_12m, ...) y los rubros (r_CODIGO). Las divisiones por cero dan "sin dato".')
    method = fields.Char(string='Método', help='Cálculo propio del motor (indicadores no contables).')
    formula_text = fields.Char(string='Fórmula legible', translate=True)
    unit = fields.Selection(UNITS, string='Unidad', required=True, default='ratio')
    direction = fields.Selection([('higher', 'Más es mejor'), ('lower', 'Menos es mejor')],
                                 string='Dirección deseada', required=True, default='higher')
    green_threshold = fields.Float(string='Sano desde', help='Más es mejor: valor mínimo sano. Menos es mejor: valor máximo sano.')
    red_threshold = fields.Float(string='Riesgo desde', help='Más es mejor: por debajo es riesgo. Menos es mejor: por encima es riesgo.')
    target = fields.Float(string='Meta')
    has_target = fields.Boolean(string='Tiene meta')
    simple_text = fields.Char(string='En palabras sencillas', translate=True)
    action_text = fields.Text(string='Qué hacer si está mal', translate=True)
    chart_type = fields.Selection(CHART_TYPES, string='Gráfico', default='line', required=True)
    in_health_score = fields.Boolean(string='Entra al puntaje de salud', default=True)
    alert_enabled = fields.Boolean(string='Generar alertas', default=True)
    is_predefined = fields.Boolean(string='Predefinido', readonly=True)
    query_id = fields.Many2one('gf.query', string='Consulta de origen', ondelete='set null')
    company_id = fields.Many2one('res.company', string='Compañía',
                                 help='Vacío: el indicador aplica a todas las compañías.')
    target_ids = fields.One2many('gf.kpi.target', 'kpi_id', string='Metas por compañía')

    _code_uniq = models.Constraint('unique(code)', 'El código del indicador debe ser único.')

    @api.constrains('formula', 'compute_type')
    def _check_formula(self):
        Engine = self.env['gf.engine']
        names = {name: 1.0 for name in Engine._variable_names()}
        for kpi in self.filtered(lambda k: k.compute_type == 'formula'):
            if not kpi.formula:
                raise ValidationError(_("El indicador %s necesita una fórmula.", kpi.name))
            try:
                safe_eval(kpi.formula, Engine._formula_context(names))
            except ZeroDivisionError:
                continue
            except Exception as e:  # noqa: BLE001
                raise ValidationError(_("La fórmula de %(kpi)s no es válida: %(error)s", kpi=kpi.name, error=e))

    def _get_target(self, company):
        self.ensure_one()
        line = self.target_ids.filtered(lambda t: t.company_id == company)[:1]
        if line:
            return line.target
        return self.target if self.has_target else None


class GfKpiTarget(models.Model):
    _name = 'gf.kpi.target'
    _description = 'Meta del indicador por compañía'

    kpi_id = fields.Many2one('gf.kpi', required=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', string='Compañía', required=True, default=lambda self: self.env.company)
    target = fields.Float(string='Meta', required=True)

    _kpi_company_uniq = models.Constraint('unique(kpi_id, company_id)', 'Ya hay una meta para esta compañía.')
