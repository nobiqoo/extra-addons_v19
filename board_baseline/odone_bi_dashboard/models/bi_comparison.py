"""Two independent BI sources on one calendar axis."""
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Domain
from odoo.tools import date_utils, format_date, get_lang

from .bi_dashboard import AGGREGATIONS, DATE_INTERVALS
from .bi_data_source import NUMERIC_TYPES


COMPARISON_KEYS = {'source_id', 'dimension_field_id', 'measure_field_id', 'aggregation', 'label', 'base_label'}
PERIOD_STEPS = {
    'day': {'days': 1}, 'week': {'weeks': 1}, 'month': {'months': 1},
    'quarter': {'months': 3}, 'year': {'years': 1},
}
PERIOD_LABELS = {'day': 'd MMM yyyy', 'week': 'd MMM yyyy', 'month': 'MMM yyyy', 'quarter': 'QQQ yyyy', 'year': 'yyyy'}
MAX_PERIODS = 730
MAX_CALCULATION_ROWS = 100_000


class BiComparisonWidget(models.Model):
    _inherit = 'bi.dashboard.widget'

    comparison_spec = fields.Json(string='Segunda fuente de la comparación', default=False)

    def _comparison_measure(self):
        self.ensure_one()
        source = self.data_source_id
        dimension, measure = self.dimension_field_id, self.measure_field_id
        if not source.has_access('read') or not self.env[source.model_name].has_access('read'):
            raise AccessError(_('No tiene permiso para consultar una fuente de esta comparación.'))
        if not source.active or source.reference_table_id:
            raise ValidationError(_('Use una fuente activa con una fecha nativa para la comparación.'))
        if (not dimension or dimension.source_id != source or dimension.calculation_kind != 'field'
                or dimension.field_type not in {'date', 'datetime'} or '.' in dimension.path
                or not self.env[source.model_name]._fields[dimension.path].store):
            raise ValidationError(_('Seleccione una fecha almacenada de esta fuente como eje de la comparación.'))
        if (self.aggregation not in AGGREGATIONS or measure and measure.source_id != source
                or self.aggregation != 'count' and (
                    not measure or measure.field_type not in NUMERIC_TYPES
                    or (self.aggregation == 'value') != (measure.calculation_kind == 'measure'))):
            raise ValidationError(_('Seleccione una medida numérica y una agregación compatibles con su fuente.'))
        if not (dimension | measure) <= source._readable_fields():
            raise AccessError(_('No tiene permiso para consultar los campos de esta comparación.'))

    def _comparison_series(self):
        """Resolve a checked secondary widget without writing a real record."""
        self.ensure_one()
        spec = self.comparison_spec
        if (not isinstance(spec, dict) or not COMPARISON_KEYS <= spec.keys()
                or spec.keys() - COMPARISON_KEYS - {'conditions'}):
            raise ValidationError(_('Revise los datos de la segunda serie.'))
        if (self.widget_type not in {'line', 'area'} or self.series_field_id or self.finance_metric
                or self.date_interval not in DATE_INTERVALS):
            raise ValidationError(_('La segunda fuente requiere un gráfico de líneas o área con eje de fecha.'))
        for key in ('source_id', 'dimension_field_id', 'measure_field_id'):
            ident = spec[key]
            if key == 'measure_field_id' and (ident is False or type(ident) is int and ident == 0):
                continue
            if type(ident) is not int or ident <= 0:
                raise ValidationError(_('Seleccione un campo o fuente válida para la segunda serie.'))
        labels = (spec['base_label'], spec['label'])
        if (any(not isinstance(label, str) or not label.strip() or len(label) > 160 for label in labels)
                or labels[0].strip().casefold() == labels[1].strip().casefold()):
            raise ValidationError(_('Escriba dos nombres distintos de hasta 160 caracteres para la comparación.'))
        if (not isinstance(spec['aggregation'], str) or spec['aggregation'] not in AGGREGATIONS
                or (self.aggregation == 'count') != (spec['aggregation'] == 'count')):
            raise ValidationError(_('Use agregaciones compatibles y la misma unidad en ambas series.'))
        source = self.env['bi.data.source'].browse(spec['source_id']).exists()
        Fields = self.env['bi.data.source.field']
        dimension = Fields.browse(spec['dimension_field_id']).exists()
        measure = Fields.browse(spec['measure_field_id'] or []).exists()
        if not source or source == self.data_source_id or not dimension or spec['measure_field_id'] and not measure:
            raise ValidationError(_('Seleccione dos fuentes distintas con sus propios campos de fecha y medida.'))
        proxy = self.new({
            'dashboard_id': self.dashboard_id.id, 'page_id': self.page_id.id, 'data_source_id': source.id,
            'dimension_field_id': dimension.id, 'measure_field_id': measure.id or False,
            'date_interval': self.date_interval, 'widget_type': self.widget_type, 'aggregation': spec['aggregation'],
        })
        self._comparison_measure()
        proxy._comparison_measure()
        return proxy, proxy._comparison_conditions(spec.get('conditions', []))

    def _comparison_conditions(self, conditions):
        if not isinstance(conditions, list) or len(conditions) > 20:
            raise ValidationError(_('Use hasta 20 condiciones para la segunda serie.'))
        result = []
        for condition in conditions:
            if not isinstance(condition, dict) or set(condition) != {'field', 'operator', 'value'}:
                raise ValidationError(_('Revise las condiciones de la segunda serie.'))
            if condition['operator'] == 'in':
                values = condition['value']
                if not isinstance(values, list) or not 1 <= len(values) <= 16:
                    raise ValidationError(_('Seleccione de 1 a 16 valores por condición de la segunda serie.'))
                spec = {'connector': '|', 'conditions': [{**condition, 'operator': '=', 'value': value} for value in values]}
            else:
                spec = {'connector': '&', 'conditions': [condition]}
            result.append(self._visual_filter_domain(spec))
        return Domain.AND(result)

    @api.constrains('comparison_spec', 'widget_type', 'finance_metric', 'dimension_field_id', 'measure_field_id',
                    'data_source_id', 'aggregation', 'date_interval', 'series_field_id')
    def _check_comparison(self):
        for widget in self.filtered('comparison_spec'):
            widget._comparison_series()

    @api.onchange('data_source_id')
    def _onchange_data_source(self):
        super()._onchange_data_source()
        self.comparison_spec = False

    def _comparison_timezone(self):
        tz = self.env.context.get('tz')
        return pytz.timezone(tz) if tz in pytz.all_timezones_set else pytz.utc

    def _comparison_date_domain(self, start=None, stop=None):
        """Both axes use the same local calendar days and half-open ranges."""
        domain = Domain(self.dimension_field_id.path, '!=', False)
        for operator, value in [('>=', start), ('<', stop)]:
            if not value:
                continue
            if self.dimension_field_id.field_type == 'datetime':
                tz = self._comparison_timezone()
                value = tz.localize(datetime.combine(value, time.min)).astimezone(pytz.utc).replace(tzinfo=None)
            domain &= Domain(self.dimension_field_id.path, operator, value)
        return domain

    def _comparison_domain(self, series, filters):
        local = {**filters, 'date_from': False, 'date_to': False}
        if series != self:
            local.update(visual_filters={}, source_filters=[spec for spec in filters.get('source_filters', [])
                         if int(spec.get('widget_id') or 0) != self.id])
        start = fields.Date.to_date(filters.get('date_from'))
        end = fields.Date.to_date(filters.get('date_to'))
        domain = series._query_domain(local) & series._comparison_date_domain(start, end + timedelta(days=1) if end else None)
        Model = self.env[series.data_source_id.model_name]
        company_field = Model._fields.get('company_id')
        if company_field and company_field.type == 'many2one' and company_field.comodel_name == 'res.company':
            company = self.dashboard_id.company_id or self.env.company
            domain &= Domain('company_id', 'in', [False, company.id])
        return domain

    def _comparison_buckets(self, domain):
        Model = self.env[self.data_source_id.model_name].with_context(fill_temporal=False, read_group_expand=False)
        dim, measure = self.dimension_field_id, self.measure_field_id
        groupby = f'{dim.path}:{self.date_interval}'
        native = (self.aggregation == 'count' or measure.calculation_kind == 'field'
                  and '.' not in measure.path and Model._fields[measure.path].store)
        aggregate = ('__count' if self.aggregation == 'count' else f'{measure.path}:{self.aggregation}') if native else 'id:array_agg'
        if not native and Model.search_count(domain, limit=MAX_CALCULATION_ROWS + 1) > MAX_CALCULATION_ROWS:
            raise ValidationError(_('Acote la comparación a 100.000 registros para evaluar las medidas calculadas.'))
        groups = Model.formatted_read_group(domain, [groupby], [aggregate], limit=MAX_PERIODS + 1)
        if len(groups) > MAX_PERIODS:
            raise ValidationError(_('Acote el período o aumente el intervalo del eje para ver la comparación.'))
        if not native:
            records = Model.browse([ident for group in groups for ident in group[aggregate]])
            engine = self._formula_engine(records)
        result = {}
        for group in groups:
            group_date = group[groupby]
            if not group_date:
                continue
            start = group_date[0]
            if dim.field_type == 'datetime':
                start = pytz.utc.localize(fields.Datetime.to_datetime(start)).astimezone(self._comparison_timezone())
            value = group[aggregate] if native else self._aggregate_field(
                Model.browse(group[aggregate]).with_prefetch(records.ids), measure, self.aggregation, records, engine)
            result[fields.Date.to_date(start)] = {
                'value': (value or 0) if self.aggregation in {'sum', 'count'} else value,
                'domain': group.get('__extra_domain', []),
            }
        return result

    def _comparison_period_start(self, day):
        if self.date_interval == 'week':
            week_start = int(get_lang(self.env).week_start) - 1
            return day - timedelta(days=(day.weekday() - week_start) % 7)
        return date_utils.start_of(day, self.date_interval)

    def _comparison_periods(self, present, filters):
        start = fields.Date.to_date(filters.get('date_from'))
        stop = fields.Date.to_date(filters.get('date_to'))
        if not (present or start or stop):
            return []
        if not present and not (start and stop):
            return []
        day = self._comparison_period_start(start) if start else min(present)
        last = self._comparison_period_start(stop) if stop else max(present)
        periods = []
        while day <= last:
            periods.append(day)
            if len(periods) > MAX_PERIODS:
                raise ValidationError(_('Acote el período o aumente el intervalo del eje para ver la comparación.'))
            day = date_utils.add(day, **PERIOD_STEPS[self.date_interval])
        return periods[:self.limit] if self.limit else periods

    def _comparison_payload(self, filters):
        proxy, conditions = self._comparison_series()
        data = [self._comparison_buckets(self._comparison_domain(self, filters)),
                proxy._comparison_buckets(self._comparison_domain(proxy, filters) & conditions)]
        periods = self._comparison_periods(data[0].keys() | data[1].keys(), filters)
        labels = [self.comparison_spec['base_label'], self.comparison_spec['label']]
        missing_domain = list(Domain.FALSE)
        datasets = []
        for index, (side, series) in enumerate((('base', self), ('comparison', proxy))):
            missing_value = 0 if series.aggregation in {'sum', 'count'} else None
            rows = data[index]
            datasets.append({'side': side, 'label': labels[index],
                             'values': [rows[period]['value'] if period in rows else missing_value for period in periods],
                             'domains': [rows[period]['domain'] if period in rows else missing_domain for period in periods]})
        return {'comparison': True, 'datasets': datasets, 'value': 0,
                'rows': [{'label': format_date(self.env, period, date_format=PERIOD_LABELS[self.date_interval]), 'period': period.isoformat(),
                          'value': datasets[0]['values'][index], 'domain': datasets[0]['domains'][index]}
                         for index, period in enumerate(periods)]}

    @api.model
    def get_comparison_detail_action(self, widget_id, side, period=False, filters=None):
        widget = self.browse(int(widget_id)).exists()
        if not widget or not widget.comparison_spec or side not in {'base', 'comparison'}:
            raise ValidationError(_('Seleccione una serie disponible de esta comparación.'))
        widget.check_access('read')
        widget.dashboard_id.check_access('read')
        filters = filters or {}
        widget = widget.with_context(bi_query_filters=filters)
        proxy, conditions = widget._comparison_series()
        series = widget if side == 'base' else proxy
        domain = widget._comparison_domain(series, filters)
        if side == 'comparison':
            domain &= conditions
        if period:
            start = fields.Date.to_date(period)
            if not start or start.isoformat() != period or widget._comparison_period_start(start) != start:
                raise ValidationError(_('Seleccione un período válido de la comparación.'))
            domain &= series._comparison_date_domain(start, date_utils.add(start, **PERIOD_STEPS[widget.date_interval]))
        return {'type': 'ir.actions.act_window', 'name': widget.comparison_spec['base_label' if side == 'base' else 'label'],
                'res_model': series.data_source_id.model_name, 'view_mode': 'list,form',
                'views': [[False, 'list'], [False, 'form']], 'domain': list(domain), 'context': {'create': False}}
