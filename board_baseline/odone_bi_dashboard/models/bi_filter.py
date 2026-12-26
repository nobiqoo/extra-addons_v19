"""Slicers share entity identities across sources, without matching display labels."""
import math
import unicodedata
from collections import Counter

from odoo import api, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain
from odoo.tools import date_utils

from .formula_engine import FormulaEngine
from .bi_scope import source_field
from .bi_data_source import X2MANY_TYPES, is_filterable_collection


ENTITY_PATHS = {
    'res.partner': ('partner_id', 'order_partner_id', 'customer_id', 'client_id',
                    'order_id.partner_id', 'move_id.partner_id'),
    'res.users': ('invoice_user_id', 'user_id', 'salesman_id', 'order_id.user_id',
                  'move_id.invoice_user_id', 'partner_id.user_id'),
    'res.country': ('country_id', 'partner_id.country_id', 'order_partner_id.country_id',
                    'order_id.partner_id.country_id', 'move_id.partner_id.country_id'),
    'res.country.state': ('state_id', 'partner_id.state_id', 'order_partner_id.state_id'),
    'product.category': ('categ_id', 'category_id', 'product_id.categ_id', 'product_tmpl_id.categ_id'),
    'product.product': ('product_id',),
    'product.template': ('product_tmpl_id', 'product_id.product_tmpl_id'),
    'res.company': ('company_id', 'order_id.company_id', 'move_id.company_id'),
    'crm.team': ('team_id', 'order_id.team_id', 'move_id.team_id'),
    'sale.order': ('order_id',),
    'account.move': ('move_id',),
}
MAX_RELATION_ROWS = 100_000
MAX_RELATION_KEYS = 10_000


def _path_field(Model, path):
    """Only many2one traversal: never multiply facts through an x2many join."""
    field = None
    parts = path.split('.')
    for index, part in enumerate(parts):
        field = Model._fields.get(part)
        if not field or not Model._has_field_access(field, 'read'):
            return None
        if index < len(parts) - 1:
            if field.type != 'many2one':
                return None
            Model = Model.env[field.comodel_name]
    return field


def _entity_path(Model, entity, preferred=None, source=None, configured=()):
    if source is not None and source.reference_table_id:
        candidates = ([preferred] if preferred else []) + source.field_ids.filtered('reference_key').mapped('path')
        return next((path for path in candidates if source_field(source, path) and
                     source_field(source, path).type == 'many2one' and source_field(source, path).comodel_name == entity), None)
    if Model._name == entity:
        return ''
    def matches(path, collections=False):
        field = _path_field(Model, path)
        return bool(field and (field.type == 'many2one' or collections and is_filterable_collection(field))
                    and field.comodel_name == entity and (field.type == 'many2one' or Model.env[entity].has_access('read')))

    if preferred and matches(preferred, collections=True):
        return preferred
    for path in ENTITY_PATHS.get(entity, ()):
        if matches(path):
            return path
    candidates = [path for path in configured if matches(path, collections=True)]
    return candidates[0] if len(candidates) == 1 else None


def _collection_membership_values(condition):
    """Only exact related IDs are transferable to a separate source."""
    if condition.operator != 'any':
        return None
    try:
        conditions = list(Domain(condition.value))
    except (TypeError, ValueError):
        return None
    if len(conditions) != 1:
        return None
    path, operator, values = conditions[0]
    if path != 'id' or operator != 'in' or not isinstance(values, (list, tuple)):
        return None
    if not values or not all(type(value) is int and value > 0 for value in values):
        return None
    return values


def collection_membership_domain(Model, path, field, values, negate=False):
    # Some standard relations, including sale.order.order_line, bypass comodel
    # search access. Limit membership to IDs readable by the current user first.
    related = Model.env[field.comodel_name].with_context(**field.context)
    readable = related.search(Domain('id', 'in', values))
    if not readable:
        return Domain.TRUE if negate else Domain.FALSE
    return Domain(path, 'not any' if negate else 'any', Domain('id', 'in', readable.ids))


def _normalized(value):
    return ''.join(char for char in unicodedata.normalize('NFKD', str(value)).casefold()
                   if not unicodedata.combining(char))


def _relationship_key(record, field, kind):
    if field.reference_key:
        value = record._raw_values().get(field.reference_key)
    else:
        value = record
        for part in field.path.split('.'):
            if not value:
                return None
            value = value[part]
    if kind.startswith('record:'):
        ident = value.id if isinstance(value, models.BaseModel) else value
        return ident if type(ident) is int and ident > 0 else None
    if kind == 'boolean':
        return value if type(value) is bool else None
    if kind == 'number':
        return value if type(value) in (int, float) and math.isfinite(value) else None
    if value is None or value is False or value == '':
        return None
    if kind == 'date':
        return fields.Date.to_string(fields.Date.to_date(value))
    return value


class BiDashboardWidget(models.Model):
    _inherit = 'bi.dashboard.widget'

    def _interactive_filter_domain(self, spec, domain, filters=None):
        self.ensure_one()
        origin = self.browse(int(spec.get('widget_id') or 0)).exists()
        if not origin or origin.dashboard_id != self.dashboard_id:
            raise ValidationError(_('El filtro no pertenece a este informe.'))
        origin.check_access('read')
        if origin.data_source_id.id != int(spec.get('source_id') or 0):
            raise ValidationError(_('La fuente del filtro no coincide con su visual.'))
        dimension = origin.dimension_field_id
        if dimension.field_type in X2MANY_TYPES:
            if dimension not in origin.data_source_id._readable_fields():
                raise AccessError(_('No tiene permiso para consultar la relación %s.', dimension.label))

            Model = self.env[origin.data_source_id.model_name]
            field = source_field(origin.data_source_id, dimension.path)

            def validate_membership(condition):
                values = _collection_membership_values(condition)
                if condition.field_expr != dimension.path or values is None:
                    raise ValidationError(_('Seleccione valores del filtro de relación.'))
                return collection_membership_domain(Model, dimension.path, field, values)

            domain = domain.map_conditions(validate_membership)
        if origin.data_source_id == self.data_source_id:
            return domain
        if origin.filter_scope == 'source':
            return None
        relationship = self.dashboard_id._manual_relationship(origin.data_source_id, self.data_source_id)
        if relationship:
            return self._manual_filter_domain(relationship, origin, domain, filters or {})
        Source = self.env[origin.data_source_id.model_name]
        Target = self.env[self.data_source_id.model_name]
        if Source._name == Target._name and not (origin.data_source_id.reference_table_id or self.data_source_id.reference_table_id):
            return domain

        # Prefer the selected entity and use unambiguous configured relations for custom models.
        dimension_field = source_field(origin.data_source_id, dimension.path) if dimension and dimension.calculation_kind == 'field' else None
        preferred_entity = (dimension_field.comodel_name if dimension_field
                            and dimension_field.type in {'many2one'} | X2MANY_TYPES else None)
        source_paths = origin.data_source_id.field_ids.filtered(
            lambda field: field.calculation_kind == 'field' and field.field_type in {'many2one'} | X2MANY_TYPES).mapped('path')
        target_paths = self.data_source_id.field_ids.filtered(
            lambda field: field.calculation_kind == 'field' and field.field_type in {'many2one'} | X2MANY_TYPES).mapped('path')
        mappings = []
        for entity in dict.fromkeys([*ENTITY_PATHS, Source._name if not origin.data_source_id.reference_table_id else None, preferred_entity]):
            if not entity:
                continue
            source_path = _entity_path(Source, entity, dimension.path if entity == preferred_entity else None,
                                       origin.data_source_id, source_paths)
            preferred = dimension.path if entity == preferred_entity else None
            target_path = _entity_path(Target, entity, preferred, self.data_source_id, target_paths)
            if source_path is not None and target_path is not None:
                mappings.append((source_path, target_path))
        mappings.sort(key=lambda item: len(item[0]), reverse=True)

        class UnrelatedCondition(Exception):
            pass

        def translate(condition):
            name = condition.field_expr
            for source_path, target_path in mappings:
                if source_path and name == source_path:
                    suffix = 'id'
                elif source_path and name.startswith(source_path + '.'):
                    suffix = name[len(source_path) + 1:]
                elif not source_path:
                    suffix = name
                else:
                    continue
                path = target_path if suffix == 'id' and target_path else '.'.join(filter(None, (target_path, suffix)))
                if not source_field(self.data_source_id, path) or not (
                    self.data_source_id.reference_table_id or _path_field(Target, path)
                ):
                    continue
                left = _path_field(Source, source_path) if source_path else None
                right = _path_field(Target, target_path) if target_path else None
                operator, value = condition.operator, condition.value
                if is_filterable_collection(left):
                    value = _collection_membership_values(condition) if suffix == 'id' else None
                    if value is None:
                        continue
                    operator = 'in'
                if is_filterable_collection(right):
                    values = [value] if operator == '=' else value if operator == 'in' else None
                    if suffix != 'id' or not isinstance(values, (list, tuple)) or not values or not all(
                        type(item) is int and item > 0 for item in values
                    ):
                        continue
                    return collection_membership_domain(Target, path, right, values)
                return Domain(path, operator, value)
            raise UnrelatedCondition

        try:
            return domain.map_conditions(translate)
        except UnrelatedCondition:
            # When the other source describes the collection's rows, evaluate the
            # entire selection on that source before passing its matching IDs back.
            # A product filter on sale lines then selects orders containing a matching line.
            path = _entity_path(Target, Source._name, source=self.data_source_id, configured=target_paths)
            collection_field = _path_field(Target, path) if path else None
            if origin.data_source_id.reference_table_id or not is_filterable_collection(collection_field):
                return None
            source_filters = {**self.env.context.get('bi_query_filters', {}), 'source_filters': []}
            base_domain = origin._query_domain(source_filters)
            records = Source.search(base_domain & domain, limit=100001)
            if len(records) > 100000:
                raise ValidationError(_('Reduzca el período para filtrar por hasta 100.000 registros relacionados.'))
            return collection_membership_domain(Target, path, collection_field, records.ids)

    def _manual_filter_domain(self, relationship, origin, selection, filters):
        forward = relationship.left_source_id == origin.data_source_id
        direction = 'left_to_right' if forward else 'right_to_left'
        if relationship.direction not in {direction, 'both'} or selection.is_true():
            return Domain.TRUE
        if not relationship._can_read_keys():
            return Domain.FALSE
        source_field = relationship.left_field_id if forward else relationship.right_field_id
        target_field = relationship.right_field_id if forward else relationship.left_field_id
        key_kind = source_field._relationship_key_kind()

        # Global dates, the origin visual's local filters and slicers on the same
        # source must select the same origin rows. Ignore filters from other
        # sources here to avoid traversing relationships recursively.
        origin_filters = {**filters, 'source_filters': [item for item in filters.get('source_filters', [])
                          if int(item.get('source_id') or 0) == origin.data_source_id.id]}
        Source = self.env[origin.data_source_id.model_name]
        records = Source.search(origin._query_domain(origin_filters) & selection, limit=MAX_RELATION_ROWS + 1)
        if len(records) > MAX_RELATION_ROWS:
            raise ValidationError(_('Reduzca el período o seleccione menos de 100.000 filas para aplicar la relación.'))
        keys = set()
        for record in records:
            try:
                value = _relationship_key(record, source_field, key_kind)
            except AccessError:
                continue
            if value is not None:
                keys.add(value)
            if len(keys) > MAX_RELATION_KEYS:
                raise ValidationError(_('Seleccione menos de 10.000 valores distintos para aplicar la relación.'))
        if key_kind.startswith('record:') and keys:
            Related = self.env[key_kind.removeprefix('record:')].with_context(active_test=False)
            keys = set(Related.search(Domain('id', 'in', sorted(keys))).ids)
        if not keys:
            return Domain.FALSE
        if not target_field.reference_key:
            return Domain(target_field.path, 'in', sorted(keys))

        # Manual tables have typed keys in JSON and a bounded number of rows.
        # Compare keys exactly and return distinct authorized row IDs.
        Target = self.env[self.data_source_id.model_name]
        candidates = Target.search(self.data_source_id._parsed_domain())
        ids = [row.id for row in candidates if _relationship_key(row, target_field, key_kind) in keys]
        return Domain('id', 'in', ids) if ids else Domain.FALSE

    @api.model
    def get_filter_options(self, widget_id, filters=None, search='', offset=0):
        widget = self.browse(int(widget_id)).exists()
        if not widget or widget.widget_type != 'filter':
            raise ValidationError(_('El filtro solicitado no existe.'))
        widget.check_access('read')
        widget = widget.with_context(bi_query_filters=filters or {})
        widget.dashboard_id.check_access('read')
        Model = self.env[widget.data_source_id.model_name]
        Model.check_access('read')
        return widget._filter_options_payload(Model, widget._query_domain(filters or {}), str(search)[:160], max(0, int(offset)))

    def _filter_options_payload(self, Model, domain, search='', offset=0):
        """Search all eligible choices; paginate instead of truncating to widget.limit."""
        dimension = self.dimension_field_id
        path = dimension.path
        page_size = 100
        if dimension.field_type in X2MANY_TYPES:
            rows = self._collection_filter_rows(Model, domain, search)[offset:offset + page_size + 1]
            return {'value': 0, 'rows': rows[:page_size], 'has_more': len(rows) > page_size,
                    'next_offset': offset + min(len(rows), page_size)}
        direct = dimension.calculation_kind == 'field' and '.' not in path and Model._fields[path].store
        field = Model._fields[path] if direct else None
        if direct and field.type in {'char', 'text', 'many2one'} and search:
            domain &= Domain(path, 'ilike', search)
        elif direct and field.type == 'selection' and search:
            matching = [key for key, label in field._description_selection(self.env) if _normalized(search) in _normalized(label)]
            domain &= Domain(path, 'in', matching)

        # SQL grouping handles large direct dimensions. Other field types use the
        # same bounded evaluator as related/calculated chart dimensions.
        if direct and (not search or field.type in {'char', 'text', 'many2one', 'selection'}):
            groupby = f'{path}:{self.date_interval}' if field.type in {'date', 'datetime'} else path
            groups = Model.formatted_read_group(
                domain, groupby=[groupby], aggregates=['__count'],
                offset=offset, limit=page_size + 1, order=f'{groupby} ASC',
            )
            rows = [{
                'label': self._serialize_label(group.get(groupby), Model, path),
                'value': group.get('__count') or 0,
                'domain': group.get('__extra_domain', []),
                'choice_value': (group.get(groupby) or [False])[0] if field.type == 'many2one' else group.get(groupby),
            } for group in groups]
        else:
            records = Model.search(domain, limit=100001)
            if len(records) > 100000:
                raise ValidationError(_('Reduzca el período para buscar filtros relacionados en hasta 100.000 registros.'))
            engine = self._formula_engine(records)
            buckets = {}
            for record in records:
                raw = self._get_path_value(record, dimension, engine)
                if dimension.field_type in {'date', 'datetime'} and raw:
                    raw = date_utils.start_of(raw, self.date_interval)
                key = ('record', raw.id or False) if isinstance(raw, models.BaseModel) else ('value', raw)
                bucket = buckets.setdefault(key, {'raw': raw, 'ids': []})
                bucket['ids'].append(record.id)
            rows = []
            for bucket in buckets.values():
                label, value = self._format_fallback_dimension(bucket['raw'], dimension)
                if search and _normalized(search) not in _normalized(label):
                    continue
                if dimension.calculation_kind != 'field':
                    row_domain = [('id', 'in', bucket['ids'])]
                elif dimension.field_type in {'date', 'datetime'} and value:
                    row_domain = [(path, '>=', value), (path, '<=', date_utils.end_of(value, self.date_interval))]
                else:
                    row_domain = [(path, '=', value)]
                rows.append({'label': label, 'value': len(bucket['ids']), 'domain': row_domain, 'choice_value': value})
            rows.sort(key=lambda row: _normalized(row['label']))
            rows = rows[offset:offset + page_size + 1]
        return {'value': 0, 'rows': rows[:page_size], 'has_more': len(rows) > page_size,
                'next_offset': offset + min(len(rows), page_size)}

    def _readable_collection_members(self, records, data_field):
        if data_field not in self.data_source_id._readable_fields():
            raise AccessError(_('No tiene permiso para consultar la relación %s.', data_field.label))
        collection = records.mapped(data_field.path)
        # An ORM relation can expose IDs. Reapply the comodel's record rules before
        # using any ID or label in a filter, count or detail table.
        field = source_field(self.data_source_id, data_field.path)
        related = self.env[field.comodel_name].with_context(**field.context)
        return related.search(Domain('id', 'in', collection.ids))

    def _collection_filter_rows(self, Model, domain, search):
        dimension = self.dimension_field_id
        records = Model.search(domain, limit=100001)
        if len(records) > 100000:
            raise ValidationError(_('Reduzca el período para consultar esta relación en hasta 100.000 registros.'))
        related = self._readable_collection_members(records, dimension)
        labels = {record.id: record.display_name for record in related}
        if search:
            term = _normalized(search)
            labels = {ident: label for ident, label in labels.items() if term in _normalized(label)}
        counts = Counter()
        for record in records:
            collection = self._get_path_value(record, dimension)
            if collection:
                counts.update(labels.keys() & set(collection.ids))
        return [{
            'label': labels[ident], 'value': counts[ident], 'choice_value': ident,
            'domain': [(dimension.path, 'any', [('id', 'in', [ident])])],
        } for ident in sorted(counts, key=lambda ident: (_normalized(labels[ident]), ident))]
