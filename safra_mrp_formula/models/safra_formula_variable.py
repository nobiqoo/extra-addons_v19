# -*- coding: utf-8 -*-
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .comun import error_sintaxis

ALCANCE_VARIABLE = [
    ('global', 'Global'),
    ('especifica', 'Específica (reemplaza)'),
]


class SafraFormulaVariable(models.Model):
    """Variable de las fórmulas (tubo, desc_tubo, mult_cadena…). Se calcula una
    vez por orden de fabricación, en orden de secuencia, antes de las fórmulas. Una
    variable específica reemplaza a la global del mismo código en sus sistemas."""
    _name = 'safra.formula.variable'
    _description = 'Variable de las fórmulas de LdM Safra'
    _inherit = ['mail.thread', 'safra.ayuda.formulas.mixin']
    _order = 'sequence, code, id'

    code = fields.Char(string='Código', required=True, index=True, tracking=True,
                       help='Nombre con el que se usa en las fórmulas: letras minúsculas, números y _.')
    name = fields.Char(string='Nombre', tracking=True)
    scope = fields.Selection(ALCANCE_VARIABLE, string='Alcance', required=True, default='global', tracking=True,
                             help='Global: para todos los sistemas. Específica (reemplaza): para los sistemas '
                                  'elegidos, en lugar de la variable global con el mismo código.')
    system_ids = fields.Many2many('safra.system', 'safra_formula_variable_system_rel', 'variable_id', 'system_id',
                                  string='Sistemas', tracking=True,
                                  help='Sistemas en los que la variable específica reemplaza a la global.')
    sequence = fields.Integer(string='Secuencia', default=10, tracking=True,
                              help='Orden de cálculo: una variable puede usar las de secuencia menor.')
    formula = fields.Text(string='Fórmula', required=True, tracking=True,
                          help="Expresión que da el valor, p. ej. 'R8' if ancho <= 2.0 else 'R16'. Puede usar las "
                               'medidas, lo elegido en el portal y las variables de secuencia menor.')
    description = fields.Text(string='Notas')
    active = fields.Boolean(default=True, tracking=True)
    ayuda_formulas_ldm = fields.Html(string='Cómo escribir las fórmulas de LdM', compute='_compute_ayuda_formulas_ldm',
                                     sanitize=False)

    def _compute_ayuda_formulas_ldm(self):
        html = self.env['safra.formula.engine']._ayuda_html()
        for rec in self:
            rec.ayuda_formulas_ldm = html

    @api.constrains('code')
    def _check_code(self):
        for rec in self:
            if not re.match(r'^[a-z_][a-z0-9_]*$', rec.code or ''):
                raise ValidationError(_('El código de la variable «%s» solo puede tener letras minúsculas sin tilde, '
                                        'números y _, y no puede empezar por número.') % rec.code)

    @api.constrains('formula')
    def _check_formula(self):
        for rec in self:
            error = error_sintaxis(rec.formula)
            if error:
                raise ValidationError(_('La fórmula de la variable %(code)s no se puede leer:\n%(error)s') % {
                    'code': rec.code, 'error': error})

    @api.constrains('scope', 'system_ids')
    def _check_scope(self):
        for rec in self:
            if rec.scope == 'especifica' and not rec.system_ids:
                raise ValidationError(_('La variable específica %s debe tener al menos un sistema.') % rec.code)

    @api.depends('code', 'scope', 'system_ids')
    def _compute_display_name(self):
        for rec in self:
            sistemas = ', '.join(rec.system_ids.mapped('code')) if rec.scope == 'especifica' else ''
            rec.display_name = '%s (%s)' % (rec.code, sistemas) if sistemas else (rec.code or '')
