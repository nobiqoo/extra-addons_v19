from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.tools import date_utils, format_date, format_datetime
from .bi_dashboard import NUMBER_UNITS
from .bi_data_source import X2MANY_TYPES
from .bi_scope import source_field


NUMERIC_TYPES = {'integer', 'float', 'monetary'}
TEMPORAL_TYPES = {'date', 'datetime'}
AGGREGATIONS = {'group', 'sum', 'avg', 'min', 'max', 'count', 'value'}


class BiDashboardTable(models.Model):
    _inherit = 'bi.dashboard.widget'

    table_mode = fields.Selection([
        ('grouped', 'Agrupada / resumen'), ('records', 'Registros / detalle'),
    ], default='grouped', required=True)
    table_columns = fields.Json(string='Columnas de tabla', default=False)
    table_query = fields.Json(string='Consulta de tabla', default=False)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if (vals.get('widget_type') == 'table' and vals.get('table_columns') == []
                    and not (vals.get('finance_metric') or vals.get('payroll_metric'))):
                raise ValidationError(_('Agregue al menos una columna a la tabla.'))
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('table_columns') == [] and any(
            vals.get('widget_type', widget.widget_type) == 'table'
            and not (vals.get('finance_metric', widget.finance_metric) or vals.get('payroll_metric', widget.payroll_metric))
            for widget in self
        ):
            raise ValidationError(_('Agregue al menos una columna a la tabla.'))
        if 'table_query' not in vals:
            reset = self.filtered(lambda widget: widget.table_query and (
                vals.get('data_source_id', widget.data_source_id.id) != widget.data_source_id.id
                or vals.get('widget_type', widget.widget_type) != 'table'
                or vals.get('finance_metric', widget.finance_metric)
                or vals.get('payroll_metric', widget.payroll_metric)
                or vals.get('presentation_progress', widget.presentation_progress)
            ))
            if reset:
                super(BiDashboardTable, reset).write({**vals, 'table_query': False})
                self -= reset
                if not self:
                    return True
        return super().write(vals)

    def _field_table_label(self, data_field):
        return self.env['bi.dashboard']._translated_designer_label(self.data_source_id, data_field)

    def _effective_table_columns(self):
        self.ensure_one()
        if isinstance(self.table_columns, list):
            return self.table_columns
        if self.table_columns not in (False, None):
            raise ValidationError(_('Las columnas deben configurarse como una lista.'))
        columns = []
        if self.dimension_field_id:
            columns.append({
                'field_id': self.dimension_field_id.id,
                'label': self._field_table_label(self.dimension_field_id), 'aggregation': 'group',
            })
        if self.aggregation == 'count':
            columns.append({'field_id': False, 'label': _('Cantidad'), 'aggregation': 'count'})
        elif self.measure_field_id:
            columns.append({
                'field_id': self.measure_field_id.id,
                'label': self._field_table_label(self.measure_field_id), 'aggregation': self.aggregation,
            })
        return columns

    def _table_configuration(self):
        self.ensure_one()
        raw_columns = self._effective_table_columns()
        if not 1 <= len(raw_columns) <= 20:
            raise ValidationError(_('La tabla debe tener entre 1 y 20 columnas.'))
        columns = []
        for index, raw in enumerate(raw_columns):
            if not isinstance(raw, dict) or raw.get('aggregation', 'group') not in AGGREGATIONS:
                raise ValidationError(_('La configuración de las columnas no es válida.'))
            try:
                field_id = int(raw.get('field_id') or 0)
            except (ValueError, TypeError) as error:
                raise ValidationError(_('Seleccione un campo válido para la columna.')) from error
            data_field = self.env['bi.data.source.field'].browse(field_id).exists() if field_id else self.env['bi.data.source.field']
            aggregation = raw.get('aggregation', 'group')
            if field_id and (not data_field or data_field.source_id != self.data_source_id):
                raise ValidationError(_('La columna no pertenece a la fuente seleccionada.'))
            if not data_field and aggregation != 'count':
                raise ValidationError(_('Seleccione el campo de cada columna.'))
            if data_field.field_type in X2MANY_TYPES and (self.table_mode != 'records' or aggregation != 'group'):
                raise ValidationError(_('Las colecciones se muestran como columnas de detalle en una tabla de registros.'))
            if aggregation == 'value' and data_field.calculation_kind != 'measure':
                raise ValidationError(_('Valor calculado requiere una medida calculada.'))
            if data_field.calculation_kind == 'measure' and aggregation != 'value' and self.table_mode == 'grouped':
                raise ValidationError(_('Seleccione Valor calculado para las medidas calculadas.'))
            temporal = data_field.field_type in TEMPORAL_TYPES and aggregation in {'min', 'max', 'value'}
            if self.table_mode == 'grouped' and aggregation not in {'group', 'count', 'value'}:
                if data_field.field_type not in NUMERIC_TYPES and not temporal:
                    raise ValidationError(_('Seleccione un número o use Mínimo/Máximo en un campo de fecha.'))
            numeric = aggregation == 'count' or data_field.field_type in NUMERIC_TYPES and (
                self.table_mode == 'records' or aggregation != 'group'
            )
            default_label = self._field_table_label(data_field) if data_field else _('Cantidad')
            label = raw.get('label') or default_label
            if not isinstance(label, str) or len(label) > 160:
                raise ValidationError(_('El título de la columna debe ser un texto de hasta 160 caracteres.'))
            width = raw.get('width', 0)
            units = raw.get('number_units', 'inherit')
            decimals = raw.get('decimal_places', -1)
            if not isinstance(width, int) or (width != 0 and not 40 <= width <= 2400):
                raise ValidationError(_('El ancho de columna debe ser 0 (automático) o entre 40 y 2.400 px.'))
            if not isinstance(units, str) or units not in {'inherit'} | {key for key, label in NUMBER_UNITS}:
                raise ValidationError(_('Seleccione una unidad de visualización válida para la columna.'))
            if not isinstance(decimals, int) or not -1 <= decimals <= 6:
                raise ValidationError(_('Los decimales de columna deben estar entre 0 y 6, o -1 para heredar el formato.'))
            columns.append({
                'key': f'c{index}', 'field': data_field, 'label': label.strip() or default_label,
                'aggregation': aggregation, 'temporal': temporal, 'numeric': numeric,
                'currency': self.currency_field if data_field and data_field.field_type == 'monetary' else False,
                'width': width, 'number_units': units, 'decimal_places': decimals,
            })
        return columns

    @api.constrains('table_columns', 'table_mode', 'widget_type', 'data_source_id', 'payroll_metric')
    def _check_table_columns(self):
        for widget in self.filtered(lambda item: item.widget_type == 'table' and not (item.finance_metric or item.payroll_metric)):
            widget._table_configuration()

    def _table_query_spec(self):
        self.ensure_one()
        spec = self.table_query
        if spec is False or spec is None:
            return {}
        if not isinstance(spec, dict) or set(spec) - {'filter', 'sort'}:
            raise ValidationError(_('La consulta de la tabla no es válida.'))
        if spec and (self.widget_type != 'table' or self.finance_metric or self.payroll_metric or self.presentation_progress):
            raise ValidationError(_('La consulta se configura en una tabla de registros o de resumen.'))
        return spec

    def _table_query_order(self, columns):
        sort = self._table_query_spec().get('sort')
        if sort is None or sort is False:
            return None
        if (not isinstance(sort, dict) or set(sort) != {'column', 'direction'}
                or type(sort['column']) is not int or not 0 <= sort['column'] < len(columns)
                or sort['direction'] not in ('asc', 'desc')):
            raise ValidationError(_('Seleccione una columna y un sentido de orden válidos.'))
        index = sort['column']
        if self.table_mode == 'records':
            field = columns[index]['field']
            runtime = self.env[self.data_source_id.model_name]._fields.get(field.path) if field else None
            if (not field or field.calculation_kind != 'field' or not runtime or not runtime.store
                    or not runtime.column_type or runtime.type in X2MANY_TYPES):
                raise ValidationError(_('Para ordenar los registros antes del límite, elija un campo almacenado de la fuente.'))
        return index, sort['direction']

    def _check_table_query_fields(self, columns):
        if self.table_query:
            readable = self.data_source_id._readable_fields()
            if any(column['field'] and column['field'] not in readable for column in columns):
                raise ValidationError(_('La consulta contiene columnas a las que no tienes acceso.'))

    @api.constrains('table_query', 'table_columns', 'table_mode', 'data_source_id', 'widget_type',
                    'finance_metric', 'payroll_metric', 'presentation_progress')
    def _check_table_query(self):
        for widget in self:
            spec = widget._table_query_spec()
            if spec:
                columns = widget._table_configuration()
                widget._check_table_query_fields(columns)
                widget._table_query_order(columns)
                if 'filter' in spec:
                    widget._visual_filter_domain(spec['filter'])

    def _query_domain(self, filters, unlinked=None):
        domain = super()._query_domain(filters, unlinked)
        spec = self._table_query_spec()
        if 'filter' in spec:
            domain &= self._visual_filter_domain(spec['filter'])
        return domain

    def _table_cell_value(self, value, data_field):
        if isinstance(value, models.BaseModel):
            return value.display_name if value else ''
        if data_field.field_type == 'boolean':
            return _('Sí') if value else _('No')
        if value is False or value is None:
            return ''
        if data_field.field_type == 'selection':
            runtime = source_field(data_field.source_id, data_field.path)
            selection = dict(runtime._description_selection(self.env))
            return selection.get(value, value)
        if data_field.field_type == 'date':
            return format_date(self.env, value)
        if data_field.field_type == 'datetime':
            return format_datetime(self.env, value)
        return value

    def _table_row(self, cells, domain, columns, *, temporal_values=None):
        # Keep label/value for compatibility with existing drill-down consumers.
        value = next((cell for cell, column in zip(cells, columns) if column['numeric'] and isinstance(cell, (int, float))), 0)
        row = {'cells': cells, 'domain': domain, 'label': str(cells[0]) if cells else '', 'value': value}
        if temporal_values:
            sort_values = {}
            for index, date_value in temporal_values.items():
                # Odoo groups dates as (start of range, localized label).
                if isinstance(date_value, (tuple, list)):
                    date_value = date_value[0]
                if isinstance(date_value, str):
                    sort_values[index] = date_value.replace(' ', 'T') or None
                else:
                    sort_values[index] = date_value.isoformat() if date_value else None
            row['sort_values'] = sort_values
        return row

    def _table_payload(self, Model, domain):
        columns = self._table_configuration()
        self._check_table_query_fields(columns)
        order = self._table_query_order(columns)
        if self.table_mode == 'records':
            record_limit = self.limit or None
            search_order = None
            if order:
                index, direction = order
                search_order = f"{columns[index]['field'].path} {direction.upper()} NULLS LAST, id"
            if self.table_query:
                fetch = list(dict.fromkeys(
                    column['field'].path for column in columns
                    if column['field'] and column['field'].calculation_kind == 'field'
                    and column['field'].path in Model._fields and Model._fields[column['field'].path].store
                    and Model._fields[column['field'].path].column_type
                ))
                records = Model.search_fetch(domain, fetch, limit=record_limit, order=search_order)
            else:
                records = Model.search(domain, limit=record_limit)
            related_names = {}
            for column in columns:
                data_field = column['field']
                if data_field.field_type in X2MANY_TYPES and data_field.path not in related_names:
                    related = self._readable_collection_members(records, data_field)
                    related_names[data_field.path] = {item.id: item.display_name for item in related}
            rows = []
            for record in records:
                cells = []
                temporal_values = {}
                for index, column in enumerate(columns):
                    data_field = column['field']
                    if not data_field:
                        cells.append(1)
                        continue
                    value = self._get_path_value(record, data_field)
                    if data_field.field_type in TEMPORAL_TYPES:
                        temporal_values[index] = value
                    if data_field.path in related_names:
                        names = related_names[data_field.path]
                        cells.append(', '.join(names[item.id] for item in value if item.id in names) if value else '')
                    else:
                        cells.append(self._table_cell_value(value, data_field))
                rows.append(self._table_row(cells, [('id', '=', record.id)], columns, temporal_values=temporal_values))
        elif all(self._can_group_table_column(Model, column) for column in columns):
            rows = self._stored_table_rows(Model, domain, columns, order)
        else:
            rows = self._related_table_rows(Model, domain, columns, order)
        return {
            'table_mode': self.table_mode,
            'columns': [{**{key: column[key] for key in ('key', 'label', 'numeric', 'currency', 'width', 'number_units', 'decimal_places')},
                         'field_path': column['field'].path if column['field'] and column['field'].calculation_kind == 'field' else False} for column in columns],
            'rows': rows, 'value': sum(row['value'] for row in rows),
        }

    @api.model
    def resize_table_columns(self, widget_id, widths):
        widget = self.browse(int(widget_id)).exists()
        if not widget or widget.widget_type != 'table':
            raise ValidationError(_('Seleccione una tabla válida.'))
        widget.dashboard_id._check_can_edit()
        columns = widget._effective_table_columns()
        if not isinstance(widths, list) or len(widths) != len(columns):
            raise ValidationError(_('La cantidad de anchos no coincide con las columnas de la tabla.'))
        widget.table_columns = [{**column, 'width': width} for column, width in zip(columns, widths)]
        return True

    def _can_group_table_column(self, Model, column):
        field = column['field']
        if not field or column['aggregation'] == 'count':
            return True
        if field.calculation_kind != 'field':
            return False
        runtime = Model._fields.get(field.path)
        if runtime:
            return runtime.store
        if not self.table_query or column['aggregation'] != 'group' or field.reference_key:
            return False
        runtime = source_field(self.data_source_id, field.path)
        return (
            runtime and runtime.store and runtime.column_type and runtime.type != 'many2one'
            and all(hop.store and hop.column_type for hop in self._table_relation_hops(Model, field.path))
        )

    def _table_relation_hops(self, Model, path):
        for part in path.split('.')[:-1]:
            hop = Model._fields[part]
            yield hop
            Model = self.env[hop.comodel_name]

    def _stored_table_rows(self, Model, domain, columns, query_order=None):
        groupby, aggregates, keys = [], [], []
        for column in columns:
            data_field, aggregation = column['field'], column['aggregation']
            if aggregation == 'group':
                key = f'{data_field.path}:{self.date_interval}' if data_field.field_type in {'date', 'datetime'} else data_field.path
                if key not in groupby:
                    groupby.append(key)
            else:
                key = '__count' if aggregation == 'count' else f'{data_field.path}:{aggregation}'
                if key not in aggregates:
                    aggregates.append(key)
            keys.append(key)
        first_metric = next((column for column in columns if column['aggregation'] != 'group'), None)
        order = f'{aggregates[0]} DESC' if groupby and aggregates else None
        if order and first_metric['temporal']:
            order += ' NULLS LAST'
        if query_order and groupby:
            index, direction = query_order
            order = ', '.join([f'{keys[index]} {direction.upper()} NULLS LAST'] + [
                key for key in groupby if key != keys[index]
            ])
        groups = Model.formatted_read_group(
            domain, groupby=groupby, aggregates=aggregates or ['__count'], limit=self.limit or None,
            order=order,
        )
        rows = []
        for group in groups:
            cells = []
            temporal_values = {}
            for index, (column, key) in enumerate(zip(columns, keys)):
                raw = group.get(key)
                if column['temporal'] or (
                    column['aggregation'] == 'group' and column['field'].field_type in TEMPORAL_TYPES
                ):
                    temporal_values[index] = raw
                if column['temporal']:
                    cells.append(self._table_cell_value(raw, column['field']))
                elif column['aggregation'] != 'group':
                    cells.append(raw or 0)
                elif column['field'].field_type == 'boolean':
                    cells.append(_('Sí') if raw else _('No'))
                elif column['field'].field_type in NUMERIC_TYPES:
                    cells.append(raw or 0)
                else:
                    field = column['field']
                    field_model = self.env[field.field_id.sudo().model]
                    cells.append(self._serialize_label(raw, field_model, field.name))
            rows.append(self._table_row(
                cells, group.get('__extra_domain', []), columns, temporal_values=temporal_values,
            ))
        return rows

    def _related_table_rows(self, Model, domain, columns, query_order=None):
        records = Model.search(domain, limit=100001)
        engine = self._formula_engine(records)
        if len(records) > 100000:
            raise ValidationError(_('Aplique filtros para resumir hasta 100.000 registros con columnas relacionadas.'))
        groups = {}
        for record in records:
            dimension_values, group_cells, filter_domain, temporal_values = [], {}, [], {}
            for index, column in enumerate(columns):
                if column['aggregation'] != 'group':
                    continue
                data_field = column['field']
                raw = self._get_path_value(record, data_field, engine)
                if isinstance(raw, models.BaseModel):
                    key = (raw._name, tuple(raw.ids))
                elif data_field.field_type in {'date', 'datetime'} and raw:
                    raw = date_utils.start_of(raw, self.date_interval)
                    key = str(raw)
                else:
                    key = (type(raw).__name__, raw)
                dimension_values.append(key)
                group_cells[index] = self._table_cell_value(raw, data_field)
                if data_field.field_type in TEMPORAL_TYPES:
                    temporal_values[index] = raw
                if data_field.calculation_kind == 'field':
                    if data_field.field_type in {'date', 'datetime'} and raw:
                        filter_domain += [(data_field.path, '>=', raw), (data_field.path, '<=', date_utils.end_of(raw, self.date_interval))]
                    else:
                        filter_domain.append((data_field.path, '=', raw.id or False if isinstance(raw, models.BaseModel) else raw))
            bucket = groups.setdefault(tuple(dimension_values), {
                'cells': group_cells, 'values': {}, 'ids': [], 'filter_domain': filter_domain,
                'temporal_values': temporal_values,
            })
            bucket['ids'].append(record.id)
            for index, column in enumerate(columns):
                if column['aggregation'] in {'group', 'value'}:
                    continue
                value = 1 if column['aggregation'] == 'count' else self._get_path_value(record, column['field'], engine)
                bucket['values'].setdefault(index, []).append(value)
        ranked_rows = []
        metric_index = next((index for index, column in enumerate(columns) if column['aggregation'] != 'group'), None)
        for bucket in groups.values():
            cells = []
            sort_value = None
            temporal_values = bucket['temporal_values']
            for index, column in enumerate(columns):
                aggregation = column['aggregation']
                if aggregation == 'group':
                    cells.append(bucket['cells'][index])
                    continue
                if aggregation == 'value':
                    value = self._aggregate_field(Model.browse(bucket['ids']), column['field'], aggregation, records, engine)
                elif column['temporal']:
                    dates = [value for value in bucket['values'][index] if value]
                    value = (min if aggregation == 'min' else max)(dates, default=None)
                else:
                    value = self._aggregate_values(bucket['values'][index], aggregation)
                if index == metric_index:
                    sort_value = value
                if column['temporal']:
                    temporal_values[index] = value
                cells.append(self._table_cell_value(value, column['field']) if column['temporal'] else value)
            row = self._table_row(cells, [('id', 'in', bucket['ids'])], columns, temporal_values=temporal_values)
            # Preserve record IDs for drilling. Native group keys can propagate to another source.
            if bucket['filter_domain'] and all(column['field'].calculation_kind == 'field' for column in columns if column['aggregation'] == 'group'):
                row['filter_domain'] = bucket['filter_domain']
            ranked_rows.append((row, sort_value))
        if query_order:
            index, direction = query_order
            filled = []
            empty = []
            for item in ranked_rows:
                row = item[0]
                value = row.get('sort_values', {}).get(index, row['cells'][index])
                if value is None or value == '':
                    empty.append(item)
                else:
                    key = (1, float(value)) if isinstance(value, (int, float)) else (0, str(value).casefold())
                    filled.append((key, item))
            filled.sort(key=lambda pair: pair[0], reverse=direction == 'desc')
            ranked_rows = [item for key, item in filled] + empty
        elif metric_index is not None:
            if columns[metric_index]['numeric']:
                ranked_rows.sort(key=lambda item: item[1] or 0, reverse=True)
            elif columns[metric_index]['temporal']:
                ranked_rows.sort(key=lambda item: (bool(item[1]), item[1] or False), reverse=True)
        return [row for row, _value in (ranked_rows[:self.limit] if self.limit else ranked_rows)]
