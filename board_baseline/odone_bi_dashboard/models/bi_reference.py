"""Typed, dashboard-owned reference tables, backed by Odoo JSON properties."""
import json
import math
import re

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.fields import Domain
from odoo.tools import OrderedSet, SQL

from .formula_engine import formula_references


COLUMN_TYPES = [('char', 'Texto'), ('float', 'Número decimal'), ('integer', 'Número entero'),
                ('date', 'Fecha'), ('boolean', 'Sí / No'), ('user', 'Usuario / asesor'), ('partner', 'Contacto / empresa')]
RELATIONS = {'user': 'res.users', 'partner': 'res.partner'}
MAX_ROWS = 2000


class ReferenceProperties(fields.Properties):
    """Resolve a property's relation on each row for Python record-rule checks.

    The native property field cannot infer the relation from an empty record:
    each reference table defines its own columns. SQL and Python must agree.
    """
    def condition_to_sql(self, field_expr, operator, value, model, alias, query):
        if '.' in field_expr and operator in {'in', 'not in'} and isinstance(value, (list, tuple, set, frozenset, OrderedSet)) and value and all(
            type(item) in (int, float) and math.isfinite(item) for item in value
        ):
            # The native properties operator treats 0 and 1 as False and True.
            # These tables store numeric values and record IDs as JSON scalars.
            left = model._field_to_sql(alias, field_expr, query)
            matches = SQL('COALESCE(%s <@ %s::jsonb, FALSE)', left, json.dumps(list(value)))
            return matches if operator == 'in' else SQL('NOT (%s)', matches)
        return super().condition_to_sql(field_expr, operator, value, model, alias, query)

    def filter_function(self, records, field_expr, operator, value):
        standard = super().filter_function(records, field_expr, operator, value)
        getter = self.expression_getter(field_expr)

        def matches(record):
            actual = getter(record)
            if isinstance(actual, models.BaseModel) and operator in {'in', 'not in', '=', '!='}:
                candidates = value if operator in {'in', 'not in'} else [value]
                found = (actual.id or False) in candidates
                return not found if operator in {'not in', '!='} else found
            return standard(record)

        return matches


def validate_columns(columns):
    if not isinstance(columns, list) or not 1 <= len(columns) <= 20:
        raise ValidationError(_('La tabla manual debe tener entre 1 y 20 columnas.'))
    keys = set()
    for column in columns:
        if not isinstance(column, dict) or set(column) != {'key', 'label', 'type'}:
            raise ValidationError(_('Revise la definición de las columnas manuales.'))
        if not isinstance(column['key'], str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,39}', column['key']) or column['key'] in keys:
            raise ValidationError(_('Cada columna necesita un código único de letras minúsculas, números y guion bajo.'))
        if not isinstance(column['label'], str) or not column['label'].strip() or len(column['label']) > 100 or column['type'] not in dict(COLUMN_TYPES):
            raise ValidationError(_('Escriba el título y seleccione el tipo de cada columna.'))
        keys.add(column['key'])


def validate_values(env, columns, values):
    if not isinstance(values, dict) or not set(values) <= {col['key'] for col in columns}:
        raise ValidationError(_('La fila contiene columnas que no pertenecen a la tabla.'))
    result = {}
    for column in columns:
        value, kind, key = values.get(column['key']), column['type'], column['key']
        if value is None or value == '' or value is False and kind != 'boolean':
            result[key] = False if kind == 'boolean' else None
            continue
        valid = (isinstance(value, str) and len(value) <= 2000 if kind == 'char' else
                 type(value) is bool if kind == 'boolean' else
                 type(value) is int and abs(value) <= 1e15 if kind == 'integer' else
                 type(value) in (float, int) and math.isfinite(value) and abs(value) <= 1e15 if kind == 'float' else
                 type(value) is int and value > 0 if kind in RELATIONS else isinstance(value, str))
        if not valid:
            raise ValidationError(_('El valor de «%s» no corresponde a su tipo.', column['label']))
        if kind == 'date':
            try:
                if fields.Date.to_string(fields.Date.to_date(value)) != value:
                    raise ValueError
            except (ValueError, TypeError):
                raise ValidationError(_('Use una fecha válida en «%s».', column['label'])) from None
        if kind in RELATIONS:
            record = env[RELATIONS[kind]].browse(value).exists()
            if not record:
                raise ValidationError(_('El registro seleccionado en «%s» no existe.', column['label']))
            record.check_access('read')
        result[key] = value
    return result


class BiReferenceTable(models.Model):
    _name = 'bi.reference.table'
    _description = 'Tabla manual de referencia BI'
    _order = 'name, id'

    name = fields.Char(required=True)
    code = fields.Char(required=True, index=True)
    dashboard_id = fields.Many2one('bi.dashboard', required=True, ondelete='cascade')
    columns = fields.Json(required=True)
    definition = fields.PropertiesDefinition(compute='_compute_definition', store=True, readonly=True)
    source_id = fields.Many2one('bi.data.source', readonly=True, ondelete='set null')
    date_key = fields.Char(string='Columna para el período del tablero')
    row_ids = fields.One2many('bi.reference.row', 'table_id')
    revision = fields.Integer(default=1, readonly=True)
    _code_unique = models.Constraint('UNIQUE(dashboard_id, code)', 'Ya existe una tabla con este código en el tablero.')

    @api.depends('columns')
    def _compute_definition(self):
        for table in self:
            table.definition = [{'name': col['key'], 'string': col['label'],
                                 'type': 'many2one' if col['type'] in RELATIONS else col['type'],
                                 **({'comodel': RELATIONS[col['type']]} if col['type'] in RELATIONS else {})}
                                for col in table.columns or []]

    @api.constrains('columns', 'code', 'date_key')
    def _check_definition(self):
        for table in self:
            validate_columns(table.columns)
            if not re.fullmatch(r'[a-z][a-z0-9_]{1,59}', table.code or ''):
                raise ValidationError(_('El código de tabla debe usar de 2 a 60 letras minúsculas, números y guion bajo.'))
            if table.date_key and not any(col['key'] == table.date_key and col['type'] == 'date' for col in table.columns):
                raise ValidationError(_('La columna de período debe ser de tipo Fecha.'))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if {'source_id', 'definition', 'revision'} & vals.keys():
                raise ValidationError(_('La fuente y la definición interna de la tabla se generan automáticamente.'))
            self.env['bi.dashboard'].browse(vals.get('dashboard_id'))._check_can_edit()
        tables = super().create(vals_list)
        for table in tables:
            table._sync_source()
        self.env.registry.clear_cache()
        return tables

    def write(self, vals):
        if {'source_id', 'definition', 'revision'} & vals.keys():
            raise ValidationError(_('La fuente y la definición interna de la tabla son de solo lectura.'))
        for table in self:
            table.dashboard_id._check_can_edit()
            if 'dashboard_id' in vals and vals['dashboard_id'] != table.dashboard_id.id:
                raise ValidationError(_('No se puede trasladar una tabla manual ni cambiar su fuente.'))
            if 'code' in vals and vals['code'] != table.code:
                raise ValidationError(_('El código de tabla se conserva para no romper las fórmulas.'))
            if 'columns' in vals:
                validate_columns(vals['columns'])
                table._check_reference_columns_in_use(vals['columns'])
        result = super().write(vals)
        if {'columns', 'name'} & vals.keys():
            for table in self:
                table._sync_source()
        if 'columns' in vals:
            for table in self:
                for row in table.row_ids:
                    validate_values(self.env, table.columns, row._raw_values())
        self.env.registry.clear_cache()
        self._touch_revision()
        return result

    def unlink(self):
        sources = self.source_id
        for table in self:
            table.dashboard_id._check_can_edit()
            if self.env['bi.source.relationship'].search_count(Domain('left_source_id', '=', table.source_id.id)
                                                               | Domain('right_source_id', '=', table.source_id.id)):
                raise ValidationError(_('Quita primero las relaciones de la tabla «%s».', table.name))
            if self.env['bi.dashboard.widget'].search_count([('data_source_id', '=', table.source_id.id)]):
                raise ValidationError(_('Quite primero los visuales que utilizan la tabla «%s».', table.name))
        result = super().unlink()
        sources.exists().sudo().unlink()  # Only metadata belonging to the authorized tables.
        self.env.registry.clear_cache()
        return result

    def _touch_revision(self):
        if self:
            self.env.cr.execute('UPDATE bi_reference_table SET revision = revision + 1 WHERE id IN %s', [tuple(self.ids)])
            self.invalidate_recordset(['revision'])

    def _check_reference_columns_in_use(self, columns):
        kinds = {col['key']: col['type'] for col in columns}
        removed = {col['key'] for col in self.columns if kinds.get(col['key']) != col['type']}
        fields_removed = self.source_id.field_ids.filtered(lambda field: field.reference_key in removed)
        if not fields_removed:
            return
        left = Domain('left_field_id', 'in', fields_removed.ids)
        right = Domain('right_field_id', 'in', fields_removed.ids)
        if self.env['bi.source.relationship'].search_count(left | right):
            raise ValidationError(_('Quita primero la relación que utiliza la columna.'))
        widgets = self.env['bi.dashboard.widget'].search([('data_source_id', '=', self.source_id.id)])
        for widget in widgets:
            used = widget.dimension_field_id | widget.measure_field_id | widget.series_field_id | widget.map_city_field_id
            if widget.widget_type == 'table':
                used |= self.env['bi.data.source.field'].browse([col['field_id'] for col in widget._effective_table_columns() if col.get('field_id')])
            if used & fields_removed:
                raise ValidationError(_('Una columna que intenta quitar se utiliza en «%s».', widget.name))
        removed_names = set(fields_removed.mapped('path') + fields_removed.mapped('label'))
        for field in self.source_id.field_ids.filtered(lambda item: item.calculation_kind != 'field'):
            if removed_names.intersection(formula_references(field.formula)):
                raise ValidationError(_('La columna se utiliza en el cálculo «%s».', field.label))

    def _sync_source(self):
        self.ensure_one()
        Source, DataField = self.env['bi.data.source'].sudo(), self.env['bi.data.source.field'].sudo()
        source = self.source_id.sudo()
        if not source:
            source = Source.create({'name': f'{self.dashboard_id.name} / {self.name} [{self.code} #{self.id}]',
                'model_id': self.env['ir.model']._get('bi.reference.row').id,
                'reference_table_id': self.id, 'include_related_fields': False,
                'domain': repr([('table_id', '=', self.id)])})
            super(BiReferenceTable, self).write({'source_id': source.id})
        else:
            source.write({'name': f'{self.dashboard_id.name} / {self.name} [{self.code} #{self.id}]'})
        properties_field = self.env['ir.model.fields']._get('bi.reference.row', 'values')
        keys = set()
        for index, col in enumerate(self.columns):
            keys.add(col['key'])
            field = source.field_ids.filtered(lambda field: field.reference_key == col['key'])
            values = {'sequence': index * 10, 'label': col['label'], 'reference_type': col['type'],
                      'role': 'both' if col['type'] in {'integer', 'float'} else 'dimension'}
            if field:
                field.write(values)
            else:
                DataField.create({'source_id': source.id, 'field_id': properties_field.id,
                                  'path': 'values.' + col['key'], 'reference_key': col['key'], **values})
        source.field_ids.filtered(lambda field: field.reference_key and field.reference_key not in keys).unlink()

    def _payload(self):
        self.ensure_one()
        self.dashboard_id._check_can_edit()
        labels = {}
        rows = []
        for row in self.row_ids.sorted('sequence'):
            raw = row._raw_values()
            for col in self.columns:
                if col['type'] in RELATIONS and raw.get(col['key']):
                    record = self.env[RELATIONS[col['type']]].browse(raw[col['key']])
                    labels[f"{RELATIONS[col['type']]}:{record.id}"] = record.display_name
            rows.append(raw)
        return {'id': self.id, 'name': self.name, 'code': self.code, 'columns': self.columns,
                'date_key': self.date_key or '', 'rows': rows, 'labels': labels,
                'source_id': self.source_id.id, 'revision': self.revision}


class BiReferenceRow(models.Model):
    _name = 'bi.reference.row'
    _description = 'Fila de una tabla de referencia BI'
    _order = 'sequence, id'

    table_id = fields.Many2one('bi.reference.table', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    values = ReferenceProperties(definition='table_id.definition')
    name = fields.Char(compute='_compute_name')

    @api.depends('table_id.name', 'sequence')
    def _compute_name(self):
        for row in self:
            row.name = f'{row.table_id.name} / {row.sequence}'

    def _raw_values(self):
        self.ensure_one()
        self.check_access('read')
        return dict(self.values._values)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            table = self.env['bi.reference.table'].browse(vals.get('table_id')).exists()
            table.dashboard_id._check_can_edit()
            vals['values'] = validate_values(self.env, table.columns, vals.get('values', {}))
        rows = super().create(vals_list)
        for table in rows.table_id:
            if len(table.row_ids) > MAX_ROWS:
                raise ValidationError(_('La tabla manual admite hasta 2.000 filas.'))
        rows.table_id._touch_revision()
        return rows

    def write(self, vals):
        if 'table_id' in vals and any(row.table_id.id != vals['table_id'] for row in self):
            raise ValidationError(_('No se puede trasladar una fila a otra tabla.'))
        for table in self.table_id:
            table.dashboard_id._check_can_edit()
            if 'values' in vals:
                validate_values(self.env, table.columns, vals['values'])
        result = super().write(vals)
        self.table_id._touch_revision()
        return result

    def unlink(self):
        for table in self.table_id:
            table.dashboard_id._check_can_edit()
        tables = self.table_id
        result = super().unlink()
        tables._touch_revision()
        return result

    @api.model
    def _visibility_domain(self, company_ids):
        # No elevated data reads: build SQL conditions from protected configuration.
        # ir.rule's `user` is a sudoed record. Explicitly restore its real privileges.
        self = self.sudo(False).with_context(allowed_company_ids=company_ids)
        manager = self.env.user.has_group('odone_bi_dashboard.group_bi_manager')
        tables = self.env['bi.reference.table'].sudo().search([
            '|', ('dashboard_id.company_id', '=', False), ('dashboard_id.company_id', 'in', self.env.companies.ids),
            *([] if manager else ['|', '|', ('dashboard_id.user_id', '=', self.env.uid),
                                 ('dashboard_id.administrator_ids', 'in', [self.env.uid]),
                                 ('dashboard_id.is_published', '=', True)]),
        ])
        return list(Domain.OR([Domain('table_id', '=', table.id) &
                              table.dashboard_id.with_env(self.env)._fixed_user_domain(table.source_id.with_env(self.env))
                              for table in tables]))


class BiReferenceSource(models.Model):
    _inherit = 'bi.data.source'

    reference_table_id = fields.Many2one('bi.reference.table', ondelete='cascade', readonly=True)

    def _parsed_domain(self):
        domain = super()._parsed_domain()
        return domain & Domain('table_id', '=', self.reference_table_id.id) if self.reference_table_id else domain

    def action_discover_fields(self):
        if self.reference_table_id:
            self.reference_table_id.dashboard_id._check_can_edit()
            self.reference_table_id._sync_source()
            return False
        return super().action_discover_fields()


class BiReferenceField(models.Model):
    _inherit = 'bi.data.source.field'

    reference_key = fields.Char(readonly=True)
    reference_type = fields.Selection(COLUMN_TYPES, readonly=True)

    @api.depends('reference_type', 'calculation_kind', 'result_type', 'field_id.ttype')
    def _compute_bi_field_type(self):
        super(BiReferenceField, self.filtered(lambda field: not field.reference_key))._compute_bi_field_type()
        for field in self.filtered('reference_key'):
            field.field_type = 'many2one' if field.reference_type in RELATIONS else field.reference_type

    @api.constrains('source_id', 'field_id', 'path', 'role', 'reference_key', 'reference_type')
    def _check_field(self):
        for field in self.filtered('reference_key'):
            column = next((col for col in field.source_id.reference_table_id.columns if col['key'] == field.reference_key), None)
            if not column or column['type'] != field.reference_type or field.path != 'values.' + field.reference_key:
                raise ValidationError(_('La columna manual no coincide con su tabla.'))
        return super(BiReferenceField, self.filtered(lambda field: not field.reference_key))._check_field()

    def _reference_value(self, row):
        self.ensure_one()
        value = row._raw_values().get(self.reference_key)
        if self.reference_type in RELATIONS:
            return self.env[RELATIONS[self.reference_type]].browse(value or [])
        return fields.Date.to_date(value) if self.reference_type == 'date' and value else value


class BiReferenceDashboard(models.Model):
    _inherit = 'bi.dashboard'

    reference_table_ids = fields.One2many('bi.reference.table', 'dashboard_id', string='Tablas manuales')

    def _copy_reference_data(self, copied):
        self.ensure_one()
        source_map, field_map, widget_map = {}, {}, {}
        for table in self.reference_table_ids:
            clone = self.env['bi.reference.table'].create({'dashboard_id': copied.id, 'name': table.name,
                'code': table.code, 'columns': table.columns, 'date_key': table.date_key})
            self.env['bi.reference.row'].create([{'table_id': clone.id, 'sequence': row.sequence, 'values': row._raw_values()} for row in table.row_ids])
            source_map[table.source_id.id] = clone.source_id.id
            for field in table.source_id.field_ids.filtered(lambda field: field.calculation_kind != 'field'):
                field.sudo().copy({'source_id': clone.source_id.id, 'owner_id': self.env.uid})
            by_path = {field.path: field.id for field in clone.source_id.field_ids}
            field_map.update({field.id: by_path[field.path] for field in table.source_id.field_ids})
        for widget in self.widget_ids.filtered(lambda widget: widget.data_source_id.id in source_map):
            values = {'data_source_id': source_map[widget.data_source_id.id],
                      **{key: field_map.get(widget[key].id, False) for key in
                         ('dimension_field_id', 'measure_field_id', 'series_field_id', 'map_city_field_id')}}
            if widget.widget_type == 'table':
                values['table_columns'] = [{**column, 'field_id': field_map.get(column.get('field_id'), False)}
                                           for column in widget._effective_table_columns()]
            widget_map[widget.id] = values
        return {'sources': source_map, 'fields': field_map, 'widgets': widget_map}

    @api.model
    def get_reference_tables(self, dashboard_id, table_id=False):
        dashboard = self.browse(int(dashboard_id)).exists()
        dashboard._check_can_edit()
        tables = [{'id': table.id, 'name': table.name, 'code': table.code, 'row_count': len(table.row_ids), 'source_id': table.source_id.id}
                  for table in dashboard.reference_table_ids]
        table = self.env['bi.reference.table'].browse(int(table_id)).exists() if table_id else False
        if table and table.dashboard_id != dashboard:
            raise ValidationError(_('La tabla manual pertenece a otro tablero.'))
        return {'tables': tables, 'table': table._payload() if table else False, 'types': COLUMN_TYPES, 'max_rows': MAX_ROWS}

    @api.model
    def save_reference_table(self, dashboard_id, values, table_id=False, revision=False):
        dashboard = self.browse(int(dashboard_id)).exists()
        dashboard._check_can_edit()
        if not isinstance(values, dict) or set(values) != {'name', 'code', 'columns', 'date_key', 'rows'}:
            raise ValidationError(_('Revise los datos de la tabla manual.'))
        if not isinstance(values['name'], str) or not values['name'].strip() or len(values['name']) > 100:
            raise ValidationError(_('Escriba un nombre de tabla de hasta 100 caracteres.'))
        validate_columns(values['columns'])
        if not isinstance(values['rows'], list) or len(values['rows']) > MAX_ROWS:
            raise ValidationError(_('La tabla manual admite hasta 2.000 filas.'))
        rows = [validate_values(self.env, values['columns'], row) for row in values['rows']]
        table = self.env['bi.reference.table'].browse(int(table_id)).exists() if table_id else False
        if table and table.dashboard_id != dashboard:
            raise ValidationError(_('La tabla manual pertenece a otro tablero.'))
        vals = {key: values[key] for key in ('name', 'code', 'columns', 'date_key')}
        with self.env.cr.savepoint():
            if table:
                self.env.cr.execute('SELECT id FROM bi_reference_table WHERE id=%s FOR UPDATE', [table.id])
                table.invalidate_recordset()
                if type(revision) is not int or table.revision != revision:
                    raise ValidationError(_('Otra persona cambió la tabla. Vuelva a abrirla antes de guardar.'))
                table._check_reference_columns_in_use(vals['columns'])
                table.row_ids.unlink()
                table.write(vals)
            else:
                table = self.env['bi.reference.table'].create({'dashboard_id': dashboard.id, **vals})
            self.env['bi.reference.row'].create([{'table_id': table.id, 'sequence': index + 1, 'values': row} for index, row in enumerate(rows)])
        return self.get_reference_tables(dashboard.id, table.id)

    @api.model
    def delete_reference_table(self, dashboard_id, table_id):
        dashboard = self.browse(int(dashboard_id)).exists()
        dashboard._check_can_edit()
        table = self.env['bi.reference.table'].browse(int(table_id)).exists()
        if not table or table.dashboard_id != dashboard:
            raise ValidationError(_('La tabla manual pertenece a otro tablero.'))
        table.unlink()
        return self.get_reference_tables(dashboard.id)


class BiReferenceWidget(models.Model):
    _inherit = 'bi.dashboard.widget'

    @api.constrains('data_source_id', 'dashboard_id')
    def _check_reference_source(self):
        for widget in self:
            table = widget.data_source_id.reference_table_id
            if table and table.dashboard_id != widget.dashboard_id:
                raise ValidationError(_('Las tablas manuales solo se utilizan en su tablero de origen.'))

    def _query_domain(self, filters, unlinked=None):
        domain = super()._query_domain(filters, unlinked)
        table = self.data_source_id.reference_table_id
        if table and table.date_key:
            for key, op in [('date_from', '>='), ('date_to', '<=')]:
                if filters.get(key):
                    domain &= Domain('values.' + table.date_key, op, fields.Date.to_string(fields.Date.to_date(filters[key])))
        return domain
