"""Filters on an existing visual are always ANDed with its protected query."""
import math

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.fields import Domain

from .bi_filter import _normalized, collection_membership_domain
from .bi_data_source import X2MANY_TYPES
from .bi_scope import source_field


EMPTY_FILTER = {'connector': '&', 'conditions': []}
OPERATORS = {'=', '!=', '>', '>=', '<', '<=', 'ilike', 'not ilike'}


class BiDashboardWidget(models.Model):
    _inherit = 'bi.dashboard.widget'

    visual_filter = fields.Json(string='Filtro inicial de la visual', default=lambda self: dict(EMPTY_FILTER))

    def _visual_filter_fields(self):
        self.ensure_one()
        allowed_types = {'char', 'text', 'selection', 'boolean', 'many2one', 'integer', 'float', 'monetary', 'date', 'datetime'} | X2MANY_TYPES
        return self.data_source_id._readable_fields().filtered(lambda field:
            field.calculation_kind == 'field' and field.field_type in allowed_types
            and not self.dashboard_id._is_technical_designer_field(field)
            and source_field(self.data_source_id, field.path))

    def _visual_filter_domain(self, spec):
        if not isinstance(spec, dict) or set(spec) != {'connector', 'conditions'} or not isinstance(spec['connector'], str) or spec['connector'] not in {'&', '|'}:
            raise ValidationError(_('El filtro de la visual no es válido.'))
        conditions = spec['conditions']
        if not isinstance(conditions, list) or len(conditions) > 20:
            raise ValidationError(_('Use hasta 20 condiciones por visual.'))
        if not conditions:
            return Domain.TRUE
        allowed = {field.path: field for field in self._visual_filter_fields()}
        domains = []
        for condition in conditions:
            if not isinstance(condition, dict) or not {'field', 'operator', 'value'} <= set(condition) or set(condition) - {'field', 'operator', 'value', 'label'}:
                raise ValidationError(_('Revise las condiciones del filtro.'))
            path, operator, value = condition['field'], condition['operator'], condition['value']
            if not isinstance(path, str) or path not in allowed or not isinstance(operator, str) or operator not in OPERATORS:
                raise ValidationError(_('Seleccione un campo y un operador permitidos.'))
            runtime = source_field(self.data_source_id, path)
            kind = runtime.type
            if kind in X2MANY_TYPES:
                if operator not in {'=', '!='} or not (type(value) is int and value > 0):
                    raise ValidationError(_('Seleccione un registro de la relación y una condición de pertenencia.'))
                Model = self.env[self.data_source_id.model_name]
                domains.append(collection_membership_domain(Model, path, runtime, [value], negate=operator == '!='))
                continue
            if operator in {'ilike', 'not ilike'} and kind not in {'char', 'text', 'selection'}:
                raise ValidationError(_('Contiene solo se aplica a campos de texto.'))
            if value is not False and value is not None:
                valid = (type(value) is int and value > 0 if kind == 'many2one' else
                         type(value) in {int, float} and math.isfinite(value) if kind in {'integer', 'float', 'monetary'} else
                         type(value) is bool if kind == 'boolean' else isinstance(value, str) and len(value) <= 1000)
                if not valid:
                    raise ValidationError(_('El valor no corresponde al tipo del campo.'))
                try:
                    if kind == 'date':
                        value = fields.Date.to_string(fields.Date.to_date(value))
                    elif kind == 'datetime':
                        value = fields.Datetime.to_string(fields.Datetime.to_datetime(value))
                except (TypeError, ValueError) as error:
                    raise ValidationError(_('Revise la fecha del filtro.')) from error
            domains.append(Domain(path, operator, value if value is not None else False))
        return Domain.AND(domains) if spec['connector'] == '&' else Domain.OR(domains)

    @api.constrains('visual_filter', 'data_source_id')
    def _check_visual_filter(self):
        for widget in self:
            widget._visual_filter_domain(widget.visual_filter or EMPTY_FILTER)

    def write(self, vals):
        if vals.get('data_source_id') and 'visual_filter' not in vals:
            changed = self.filtered(lambda widget: widget.data_source_id.id != vals['data_source_id'])
            if changed:
                super(BiDashboardWidget, changed).write({**vals, 'visual_filter': dict(EMPTY_FILTER)})
                self -= changed
                if not self:
                    return True
        return super().write(vals)

    def _query_domain(self, filters, unlinked=None):
        domain = super()._query_domain(filters, unlinked)
        specs = filters.get('visual_filters') or {}
        if not isinstance(specs, dict) or len(specs) > 200:
            raise ValidationError(_('Los filtros de las visuales no son válidos.'))
        spec = specs.get(str(self.id), self.visual_filter or EMPTY_FILTER)
        return domain & self._visual_filter_domain(spec)

    def _get_widget_payload(self, filters):
        payload = super()._get_widget_payload(filters)
        payload['visual_filter'] = (filters.get('visual_filters') or {}).get(str(self.id), self.visual_filter or EMPTY_FILTER)
        payload['saved_visual_filter'] = self.visual_filter or EMPTY_FILTER
        payload['date_filter_unavailable'] = bool((filters.get('date_from') or filters.get('date_to'))
            and not (self.comparison_spec or self.payroll_metric) and not self.data_source_id.date_field_id and not self.data_source_id.reference_table_id.date_key)
        return payload

    @api.model
    def get_visual_filter_fields(self, widget_id, search='', selected_paths=None):
        widget = self.browse(int(widget_id)).exists()
        if not widget:
            raise ValidationError(_('La visual ya no existe.'))
        widget.check_access('read')
        widget.dashboard_id.check_access('read')
        self.env[widget.data_source_id.model_name].check_access('read')
        return widget._visual_filter_fields_payload(search, selected_paths)

    def _visual_filter_fields_payload(self, search='', selected_paths=None):
        self.ensure_one()
        query = _normalized(str(search)[:160])
        selected = set(str(path) for path in (selected_paths or [])[:20])
        priority = set((self.dimension_field_id | self.measure_field_id | self.series_field_id).mapped('path'))
        candidates = []
        for field in self._visual_filter_fields():
            label = self.dashboard_id._translated_designer_label(self.data_source_id, field)
            if field.path in selected or (query and query in _normalized(label + ' ' + field.path)) or (not query and (not self.dashboard_id._is_advanced_designer_field(field) or field.path in priority)):
                runtime = source_field(self.data_source_id, field.path)
                candidates.append({'path': field.path, 'label': label, 'type': runtime.type,
                                   'relation': runtime.comodel_name if runtime.type in {'many2one'} | X2MANY_TYPES else '',
                                   'selection': runtime._description_selection(self.env) if runtime.type == 'selection' else []})
        candidates.sort(key=lambda field: (field['path'] not in selected, field['path'] not in priority, _normalized(field['label'])))
        return candidates[:100]

    @api.model
    def get_visual_filter_choices(self, widget_id, path, filters=None, search='', offset=0):
        widget = self.browse(int(widget_id)).exists()
        if not widget:
            raise ValidationError(_('La visual ya no existe.'))
        widget.check_access('read')
        widget.dashboard_id.check_access('read')
        return widget._visual_filter_choices_payload(path, filters, search, offset)

    def _visual_filter_choices_payload(self, path, filters=None, search='', offset=0, *, query_draft=False):
        self.ensure_one()
        Model = self.env[self.data_source_id.model_name]
        Model.check_access('read')
        field = self._visual_filter_fields().filtered(lambda item: item.path == path)
        if not field or field.field_type not in {'many2one'} | X2MANY_TYPES:
            raise ValidationError(_('Seleccione un campo relacionado permitido.'))
        # Choices come from the same protected rows as the report, not a global name_search.
        filters = {**(filters or {}), 'visual_filters': {**((filters or {}).get('visual_filters') or {}), str(self.id): EMPTY_FILTER}}
        widget = self.with_context(bi_query_filters=filters)
        proxy = self.new({'dashboard_id': self.dashboard_id.id, 'data_source_id': self.data_source_id.id,
                          'dimension_field_id': field.id, 'widget_type': 'filter', 'aggregation': 'count', 'date_interval': 'day'})
        domain = widget._query_domain(filters)
        search = str(search)[:160]
        checks_related = query_draft and field.field_type == 'many2one'
        if checks_related:
            runtime = source_field(self.data_source_id, path)
            related = self.env[runtime.comodel_name].with_context(active_test=False)
            related.check_access('read')
            if not self.data_source_id.reference_table_id:
                matching = related._search(Domain('display_name', 'ilike', search) if search else Domain.TRUE)
                domain &= Domain(path, 'in', matching) if search else (
                    Domain(path, '=', False) | Domain(path, 'in', matching)
                )
                search = ''
        result = proxy._filter_options_payload(Model, domain, search, max(0, int(offset)))
        rows = [{'value': row['choice_value'], 'label': row['label']} for row in result['rows']]
        if checks_related and self.data_source_id.reference_table_id:
            allowed = set(related.search([('id', 'in', [row['value'] for row in rows if row['value']])]).ids)
            rows = [row for row in rows if not row['value'] or row['value'] in allowed]
        return {'rows': rows,
                'has_more': result['has_more'], 'next_offset': result['next_offset']}

    @api.model
    def validate_visual_filter(self, widget_id, spec):
        widget = self.browse(int(widget_id)).exists()
        if not widget:
            raise ValidationError(_('La visual ya no existe.'))
        widget.check_access('read')
        widget.dashboard_id.check_access('read')
        Model = self.env[widget.data_source_id.model_name]
        Model.check_access('read')
        Model.search_count(widget._query_domain({'visual_filters': {str(widget.id): spec}}), limit=1)
        return True

    @api.model
    def save_visual_filter(self, widget_id, spec):
        widget = self.browse(int(widget_id)).exists()
        if not widget:
            raise ValidationError(_('La visual ya no existe.'))
        widget.dashboard_id._check_can_edit()
        widget._visual_filter_domain(spec)
        widget.write({'visual_filter': spec})  # Native page locks and write rules still apply.
        return True


class BiDashboard(models.Model):
    _inherit = 'bi.dashboard'

    def _table_query_draft(self, dashboard_id, source_id):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        source = self.env['bi.data.source'].browse(int(source_id)).exists()
        if not source or not source.active:
            raise ValidationError(_('Seleccione una fuente de datos válida.'))
        source.check_access('read')
        self.env[source.model_name].check_access('read')
        if source.reference_table_id and source.reference_table_id.dashboard_id != dashboard:
            raise ValidationError(_('La tabla manual pertenece a otro tablero.'))
        return self.env['bi.dashboard.widget'].new({
            'dashboard_id': dashboard.id,
            'data_source_id': source.id,
            'widget_type': 'table',
        })

    @api.model
    def get_table_query_fields(self, dashboard_id, source_id, search='', selected_paths=None):
        draft = self._table_query_draft(dashboard_id, source_id)
        return draft._visual_filter_fields_payload(search, selected_paths)

    @api.model
    def get_table_query_choices(self, dashboard_id, source_id, path, filters=None, search='', offset=0):
        draft = self._table_query_draft(dashboard_id, source_id)
        return draft._visual_filter_choices_payload(path, filters, search, offset, query_draft=True)
