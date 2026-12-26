# -*- coding: utf-8 -*-

from odoo import api, fields, models
from odoo.exceptions import ValidationError

# Prefijo de la etiqueta de la columna según el modelo del campo:
# "move.x_campo" se lee de la factura y "partner.x_campo" de su contacto.
STATEMENT_FIELD_PREFIXES = {
    'move': 'account.move',
    'partner': 'res.partner',
}

# Tipos que no se pueden mostrar como una celda del informe
EXCLUDED_FIELD_TYPES = (
    'binary', 'html', 'one2many', 'json', 'properties',
    'properties_definition', 'reference', 'many2one_reference',
)

FIGURE_TYPE_BY_FIELD_TYPE = {
    'integer': 'integer',
    'float': 'float',
    'monetary': 'monetary',
    'date': 'date',
    'datetime': 'datetime',
    'boolean': 'boolean',
}


def parse_statement_label(label):
    """ Devuelve (modelo, campo) si la etiqueta es de una columna dinámica
    ("move.campo" / "partner.campo"), si no (None, None). """
    prefix, dot, field_name = (label or '').partition('.')
    if dot and field_name and prefix in STATEMENT_FIELD_PREFIXES:
        return STATEMENT_FIELD_PREFIXES[prefix], field_name
    return None, None


class AccountReportColumn(models.Model):
    _inherit = 'account.report.column'

    statement_field_id = fields.Many2one(
        'ir.model.fields',
        string='Campo factura/contacto',
        ondelete='cascade',
        domain=[
            ('model', 'in', list(STATEMENT_FIELD_PREFIXES.values())),
            ('ttype', 'not in', EXCLUDED_FIELD_TYPES),
        ],
        help='Campo de la factura (account.move) o de su contacto (res.partner) '
             'que se muestra en esta columna del informe Estados de cuentas. '
             'Se puede buscar por su nombre técnico.',
    )
    statement_field_name = fields.Char(
        related='statement_field_id.name', string='Nombre técnico')

    @api.model
    def _statement_column_vals(self, field):
        prefix = next(key for key, model in STATEMENT_FIELD_PREFIXES.items() if model == field.model)
        return {
            'expression_label': f'{prefix}.{field.name}',
            'figure_type': FIGURE_TYPE_BY_FIELD_TYPE.get(field.ttype, 'string'),
        }

    @api.onchange('statement_field_id')
    def _onchange_statement_field_id(self):
        if self.statement_field_id:
            self.update(self._statement_column_vals(self.statement_field_id))
            self.name = self.statement_field_id.field_description

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('statement_field_id'):
                field = self.env['ir.model.fields'].browse(vals['statement_field_id'])
                vals.update(self._statement_column_vals(field))
                vals.setdefault('name', field.field_description)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('statement_field_id'):
            field = self.env['ir.model.fields'].browse(vals['statement_field_id'])
            vals = {**vals, **self._statement_column_vals(field)}
        return super().write(vals)

    @api.constrains('expression_label', 'statement_field_id')
    def _check_statement_field(self):
        for column in self:
            model_name, field_name = parse_statement_label(column.expression_label)
            if not model_name:
                if column.statement_field_id:
                    raise ValidationError(self.env._(
                        "La columna «%s» tiene un campo de factura/contacto pero su etiqueta no es "
                        "de la forma move.<campo> o partner.<campo>.", column.name))
                continue
            field = self.env[model_name]._fields.get(field_name)
            if not field:
                raise ValidationError(self.env._(
                    "El campo «%(field)s» no existe en %(model)s (columna «%(column)s»).",
                    field=field_name, model=model_name, column=column.name))
            if field.type in EXCLUDED_FIELD_TYPES:
                raise ValidationError(self.env._(
                    "El campo «%(field)s» es de tipo %(type)s y no se puede mostrar como columna "
                    "(columna «%(column)s»).",
                    field=field_name, type=field.type, column=column.name))
