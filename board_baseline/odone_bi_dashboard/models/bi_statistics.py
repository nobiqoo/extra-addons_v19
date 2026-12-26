"""Record-level numeric charts for the dashboard."""

from math import ceil, exp, isfinite, log2, pi, sqrt
from statistics import fmean, pstdev
from sys import float_info

from odoo import _, api, models
from odoo.exceptions import AccessError, ValidationError

from .bi_data_source import NUMERIC_TYPES
from .bi_dashboard import STATISTICAL_TYPES


SERIES_TYPES = {'boolean', 'char', 'many2one', 'selection'}
MAX_OBSERVATIONS = 10000
MAX_SCATTER_SERIES = 12


def _numeric(value):
    return type(value) in (int, float) and isfinite(value)


def _distribution(values):
    if not values:
        return {'bins': [], 'curve': [], 'mean': None, 'deviation': None}

    count = len(values)
    scale = max(abs(value) for value in values) or 1
    normalized = [value / scale for value in values]
    mean = fmean(normalized)
    deviation = pstdev(normalized)
    lower, upper = min(normalized), max(normalized)
    if lower == upper:
        value = values[0]
        return {'bins': [{'x': value, 'y': count, 'lower': value, 'upper': value}],
                'curve': [], 'mean': value, 'deviation': 0}

    fit = count >= 3 and deviation > 0
    if fit:
        largest = float_info.max / scale
        lower = max(-largest, min(lower, mean - 3 * deviation))
        upper = min(largest, max(upper, mean + 3 * deviation))

    bin_count = ceil(log2(count)) + 1
    width = (upper - lower) / bin_count
    counts = [0] * bin_count
    for value in normalized:
        counts[min(bin_count - 1, int((value - lower) / width))] += 1

    bins = [{
        'x': (lower + width * (index + 0.5)) * scale,
        'lower': (lower + width * index) * scale,
        'upper': (lower + width * (index + 1)) * scale,
        'y': frequency,
    } for index, frequency in enumerate(counts)]
    curve = []
    if fit:
        # Convert normal density to the same frequency scale as the histogram.
        factor = count * (width / deviation) / sqrt(2 * pi)
        for step in range(81):
            value = lower + (upper - lower) * step / 80
            z_score = (value - mean) / deviation
            curve.append({'x': value * scale, 'y': factor * exp(-0.5 * z_score * z_score)})

    return {'bins': bins, 'curve': curve, 'mean': mean * scale, 'deviation': deviation * scale}


class BiDashboardStatistics(models.Model):
    _inherit = 'bi.dashboard.widget'

    @api.constrains('finance_metric', 'presentation_progress', 'comparison_spec')
    def _check_statistical_metric(self):
        for widget in self.filtered(lambda item: item.widget_type in STATISTICAL_TYPES):
            widget._check_statistical_configuration()

    def _check_statistical_configuration(self):
        self.ensure_one()
        x_field, y_field, series = self.dimension_field_id, self.measure_field_id, self.series_field_id
        required = x_field if self.widget_type == 'gaussian' else x_field | y_field
        if (not x_field or (self.widget_type == 'scatter' and not y_field)
                or any(field.field_type not in NUMERIC_TYPES or field.calculation_kind == 'measure'
                       for field in required)):
            raise ValidationError(_('Seleccione campos o columnas calculadas numéricas por registro.'))
        if self.widget_type == 'scatter' and x_field == y_field:
            raise ValidationError(_('Seleccione un campo diferente para cada eje de la dispersión.'))
        if self.widget_type == 'scatter' and series and (
            series.field_type not in SERIES_TYPES or series.calculation_kind == 'measure'
        ):
            raise ValidationError(_('Seleccione un campo categórico para colorear los puntos de dispersión.'))
        if self.finance_metric or self.payroll_metric or self.presentation_progress or self.comparison_spec:
            raise ValidationError(_('Use una fuente de registros para crear el gráfico estadístico.'))
        relevant_fields = required if self.widget_type == 'gaussian' else required | series
        if relevant_fields - self.data_source_id._readable_fields():
            raise AccessError(_('No tiene acceso a todos los campos del gráfico estadístico.'))

    def _statistical_payload(self, Model, domain):
        self._check_statistical_configuration()
        x_field, y_field, series = self.dimension_field_id, self.measure_field_id, self.series_field_id
        fields = x_field if self.widget_type == 'gaussian' else x_field | y_field | series
        limit = self.limit or MAX_OBSERVATIONS
        fetch = list(dict.fromkeys(
            field.path for field in fields
            if field.calculation_kind == 'field' and field.path in Model._fields
        ))
        records = Model.search_fetch(domain, fetch, limit=limit + 1, order='id')
        observed = records[:limit]
        engine = self._formula_engine(observed) if any(field.calculation_kind == 'column' for field in fields) else None
        statistics = {
            'x_label': self.env['bi.dashboard']._translated_designer_label(self.data_source_id, x_field),
            'scanned': len(observed),
            'truncated': len(records) > limit,
        }
        if self.widget_type == 'scatter':
            statistics.update(self._scatter_observations(observed, engine, x_field, y_field, series))
        else:
            values = [self._get_path_value(record, x_field, engine) for record in observed]
            values = [value for value in values if _numeric(value)]
            statistics.update(_distribution(values), count=len(values))

        return {'value': statistics['count'], 'rows': [], 'statistical': statistics}

    def _scatter_observations(self, records, engine, x_field, y_field, series):
        groups = {}
        for record in records:
            x = self._get_path_value(record, x_field, engine)
            y = self._get_path_value(record, y_field, engine)
            if not _numeric(x) or not _numeric(y):
                continue
            raw = self._get_path_value(record, series, engine) if series else None
            key = self._series_group_key(raw)
            if key not in groups:
                label = self._format_fallback_dimension(raw, series)[0] if series else self.name
                groups[key] = {'label': label, 'points': []}
            groups[key]['points'].append({'x': x, 'y': y, 'record_id': record.id})

        datasets = sorted(groups.values(), key=lambda group: -len(group['points']))
        if len(datasets) > MAX_SCATTER_SERIES:
            datasets = datasets[:MAX_SCATTER_SERIES - 1] + [{
                'label': _('Otros grupos'),
                'points': [point for group in datasets[MAX_SCATTER_SERIES - 1:] for point in group['points']],
            }]
        return {
            'y_label': self.env['bi.dashboard']._translated_designer_label(self.data_source_id, y_field),
            'groups': datasets,
            'count': sum(len(group['points']) for group in datasets),
        }
