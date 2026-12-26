import ast

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from .bi_response import can_read_first_sent_email
from .formula_engine import formula_references, formula_uses_sent_email


NUMERIC_TYPES = {'integer', 'float', 'monetary'}
X2MANY_TYPES = {'one2many', 'many2many'}
DIMENSION_TYPES = {
    'boolean', 'char', 'date', 'datetime', 'integer', 'float', 'monetary',
    'many2one', 'selection', 'text',
} | X2MANY_TYPES
DISCOVERABLE_TYPES = DIMENSION_TYPES | NUMERIC_TYPES
TECHNICAL_FIELDS = {
    'id', 'display_name', '__last_update', 'create_uid', 'write_uid',
    'password', 'totp_secret', 'api_key', 'signup_token',
}


def is_filterable_collection(field):
    return bool(field and field.type in X2MANY_TYPES and field.store)


class BiDataSource(models.Model):
    _name = 'bi.data.source'
    _description = 'Fuente de datos BI'
    _inherit = ['mail.thread']
    _order = 'name'

    name = fields.Char(required=True, tracking=True)
    active = fields.Boolean(default=True)
    model_id = fields.Many2one(
        'ir.model', required=True, ondelete='cascade', tracking=True,
        domain=[('transient', '=', False)],
    )
    model_name = fields.Char(
        string='Nombre técnico', related='model_id.model', store=True, readonly=True,
    )
    domain = fields.Text(
        default='[]', required=True,
        help='Dominio base de Odoo. Ejemplo: [("state", "=", "sale")].',
    )
    date_field_id = fields.Many2one(
        'ir.model.fields', string='Campo de fecha', ondelete='set null',
        domain="[('model_id', '=', model_id), ('ttype', 'in', ['date', 'datetime']), ('store', '=', True)]",
    )
    field_ids = fields.One2many('bi.data.source.field', 'source_id', string='Campos permitidos')
    include_related_fields = fields.Boolean(
        string='Incluir campos relacionados', default=True,
        help='Incluye los campos del modelo relacionado a través de relaciones muchos-a-uno.',
    )
    description = fields.Text()

    _model_unique = models.Constraint('UNIQUE(model_id, name)', 'Ya existe una fuente con este nombre para el modelo.')

    @api.constrains('date_field_id', 'model_id')
    def _check_date_field(self):
        for rec in self:
            if rec.date_field_id and rec.date_field_id.model_id != rec.model_id:
                raise ValidationError(_('El campo de fecha debe pertenecer al modelo de la fuente.'))
            if rec.date_field_id and not self.env[rec.model_name]._fields[rec.date_field_id.name].store:
                raise ValidationError(_('El campo de fecha debe estar almacenado en la base de datos.'))

    @api.constrains('domain')
    def _check_domain(self):
        for rec in self:
            rec._parsed_domain()

    def _parsed_domain(self):
        self.ensure_one()
        try:
            domain = ast.literal_eval(self.domain or '[]')
            if not isinstance(domain, (list, tuple)):
                raise ValueError
            return Domain(domain)
        except (SyntaxError, ValueError, TypeError) as error:
            raise ValidationError(_('El dominio de la fuente no es válido.')) from error

    def _readable_fields(self):
        """Check every relation hop and calculation dependency, even on an empty dataset."""
        self.ensure_one()
        by_path = {field.path: field for field in self.field_ids}
        checked = {}
        def allowed(field, visiting=frozenset()):
            if field.path in checked:
                return checked[field.path]
            if field.path in visiting:
                return False
            if field.reference_key:
                result = bool(self.reference_table_id)
            elif field.calculation_kind != 'field':
                result = all(path in by_path and allowed(by_path[path], visiting | {field.path})
                             for path in formula_references(field.formula))
                if result and formula_uses_sent_email(field.formula):
                    result = can_read_first_sent_email(self)
            else:
                Model, result = self.env[self.model_name], True
                for part in field.path.split('.'):
                    runtime = Model._fields.get(part)
                    if not runtime or not Model._has_field_access(runtime, 'read'):
                        result = False
                        break
                    if runtime.type in X2MANY_TYPES:
                        result = is_filterable_collection(runtime) and self.env[runtime.comodel_name].has_access('read')
                        break
                    if runtime.type == 'many2one':
                        Model = self.env[runtime.comodel_name]
            checked[field.path] = result
            return result
        return self.field_ids.filtered(allowed)

    def action_discover_fields(self):
        """Discover fields and collections without traversing collections as scalar paths."""
        self.ensure_one()
        self.check_access('write')
        Model = self.env[self.model_name]
        Model.check_access('read')
        IrField = self.env['ir.model.fields'].sudo()
        existing_paths = set(self.field_ids.mapped('path'))
        commands = []

        def add_field(ir_field, path, label, is_related=False):
            if path in existing_paths or ir_field.ttype not in DISCOVERABLE_TYPES:
                return
            FieldModel = self.env[ir_field.model]
            runtime_field = FieldModel._fields.get(ir_field.name)
            if not runtime_field or not FieldModel._has_field_access(runtime_field, 'read'):
                return
            if runtime_field.type in X2MANY_TYPES and (
                not is_filterable_collection(runtime_field) or not self.env[runtime_field.comodel_name].has_access('read')
            ):
                return
            role = 'both' if ir_field.ttype in NUMERIC_TYPES else 'dimension'
            commands.append(fields.Command.create({
                'field_id': ir_field.id,
                'path': path,
                'label': label,
                'role': role,
                'is_related': is_related,
            }))
            existing_paths.add(path)

        direct_fields = IrField.search([
            ('model_id', '=', self.model_id.id),
            ('name', 'not in', list(TECHNICAL_FIELDS)),
            ('ttype', 'in', list(DISCOVERABLE_TYPES)),
        ], order='field_description, id')
        for ir_field in direct_fields:
            add_field(ir_field, ir_field.name, ir_field.field_description)

        if self.include_related_fields:
            relation_fields = direct_fields.filtered(
                lambda field: field.ttype == 'many2one' and field.relation
            )
            for relation in relation_fields:
                if relation.relation not in self.env.registry:
                    continue
                related_model = self.env[relation.relation]
                relation_field = Model._fields.get(relation.name)
                if not relation_field or not Model._has_field_access(relation_field, 'read') or not related_model.has_access('read'):
                    continue
                target_fields = IrField.search([
                    ('model', '=', relation.relation),
                    ('name', 'not in', list(TECHNICAL_FIELDS)),
                    ('ttype', 'in', list(DISCOVERABLE_TYPES)),
                ], order='field_description, id')
                for target in target_fields:
                    add_field(
                        target,
                        f'{relation.name}.{target.name}',
                        f'{relation.field_description} › {target.field_description}',
                        is_related=True,
                    )
        if commands:
            self.write({'field_ids': commands})
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Campos preparados'),
                'message': _('%s campos disponibles para el diseñador.', len(self.field_ids)),
                'type': 'success',
                'sticky': False,
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }


class BiDataSourceField(models.Model):
    _name = 'bi.data.source.field'
    _description = 'Campo permitido de una fuente BI'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    source_id = fields.Many2one('bi.data.source', required=True, ondelete='cascade')
    model_id = fields.Many2one(related='source_id.model_id', readonly=True)
    field_id = fields.Many2one(
        'ir.model.fields', required=True, ondelete='cascade',
        domain="[('model_id', '=', model_id)]",
    )
    name = fields.Char(related='field_id.name', store=True, readonly=True)
    path = fields.Char(
        string='Ruta', index=True,
        help='Ruta desde el modelo principal. Ejemplo: partner_id.country_id.',
    )
    label = fields.Char(required=True)
    field_type = fields.Selection(related='field_id.ttype', store=True, readonly=True)
    is_related = fields.Boolean(string='Relacionado', default=False, readonly=True)
    role = fields.Selection([
        ('dimension', 'Dimensión'),
        ('measure', 'Medida'),
        ('both', 'Dimensión y medida'),
    ], required=True, default='dimension')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('field_id') and not vals.get('path'):
                vals['path'] = self.env['ir.model.fields'].browse(vals['field_id']).name
        return super().create(vals_list)

    @api.onchange('field_id')
    def _onchange_field_id(self):
        if self.field_id:
            self.label = self.field_id.field_description
            self.path = self.field_id.name
            self.is_related = False
            self.role = 'both' if self.field_id.ttype in NUMERIC_TYPES else 'dimension'

    @api.constrains('source_id', 'field_id', 'path', 'role')
    def _check_field(self):
        for rec in self:
            if rec.calculation_kind != 'field':
                rec._check_calculated_definition()
                continue
            if not rec.path:
                raise ValidationError(_('El campo debe tener una ruta.'))
            current_model = self.env[rec.source_id.model_name]
            parts = rec.path.split('.')
            for index, part in enumerate(parts):
                model_field = current_model._fields.get(part)
                if not model_field:
                    raise ValidationError(_('La ruta %s no es válida.', rec.path))
                if index < len(parts) - 1:
                    if model_field.type != 'many2one':
                        raise ValidationError(_('Las relaciones intermedias deben ser muchos-a-uno.'))
                    current_model = self.env[model_field.comodel_name]
            if model_field.name != rec.field_id.name or current_model._name != rec.field_id.model:
                raise ValidationError(_('El campo final no coincide con la ruta configurada.'))
            if model_field.type in X2MANY_TYPES and not is_filterable_collection(model_field):
                raise ValidationError(_('La colección debe estar almacenada para poder utilizarse como filtro.'))
            if rec.role in ('measure', 'both') and rec.field_type not in NUMERIC_TYPES:
                raise ValidationError(_('Las medidas deben usar campos numéricos o monetarios.'))
            if rec.role in ('dimension', 'both') and rec.field_type not in DIMENSION_TYPES:
                raise ValidationError(_('Este tipo de campo no puede utilizarse como dimensión.'))

    @api.constrains('source_id', 'path')
    def _check_unique_path(self):
        for rec in self:
            if self.search_count([
                ('source_id', '=', rec.source_id.id),
                ('path', '=', rec.path),
                ('id', '!=', rec.id),
            ]):
                raise ValidationError(_('La ruta %s ya está disponible en esta fuente.', rec.path))

    def init(self):
        self.env.cr.execute("""
            UPDATE bi_data_source_field
               SET path = name
             WHERE path IS NULL OR path = ''
        """)
