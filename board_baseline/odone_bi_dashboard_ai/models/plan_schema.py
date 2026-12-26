"""One bounded schema for both the Responses API and server-side validation."""
import math

from odoo import _
from odoo.exceptions import ValidationError


def obj(properties):
    return {'type': 'object', 'properties': properties, 'required': list(properties), 'additionalProperties': False}


def text(length=160):
    return {'type': 'string', 'maxLength': length}


def enum(values):
    return {'type': 'string', 'enum': values.split()}


def array(items, limit):
    return {'type': 'array', 'items': items, 'maxItems': limit}


LAYOUT_SCHEMA = {**obj({
    'x': {'type': 'integer', 'minimum': 0, 'maximum': 1080},
    'y': {'type': 'integer', 'minimum': 0, 'maximum': 20000},
    'width': {'type': 'integer', 'minimum': 120, 'maximum': 1200},
    'height': {'type': 'integer', 'minimum': 80, 'maximum': 1600},
}), 'type': ['object', 'null'], 'description': 'Posición en un lienzo de 1200 px: x + width <= 1200. KPI mínimo 120x80; otras visuales mínimo 180x120. Use null para distribución automática.'}

APPEARANCE_SCHEMA = {**obj({
    'border_color': {'type': ['string', 'null'], 'maxLength': 7},
    'border_width': {'type': ['integer', 'null'], 'minimum': 0, 'maximum': 12},
    'border_radius': {'type': ['integer', 'null'], 'minimum': 0, 'maximum': 80},
    'font_size': {'type': ['integer', 'null'], 'minimum': 10, 'maximum': 72},
    'chart_grid': {'type': ['boolean', 'null']},
    'grid_color': {'type': ['string', 'null'], 'maxLength': 7},
    'show_title': {'type': ['boolean', 'null']},
    'value_unit': {'type': ['string', 'null'], 'enum': [None, 'none', 'percent', 'ratio_percent', 'hours', 'days', 'times']},
    'decimal_places': {'type': ['integer', 'null'], 'minimum': 0, 'maximum': 6},
    'currency_field': {'type': ['string', 'null'], 'maxLength': 3},
}), 'type': ['object', 'null']}

CONDITION_SCHEMA = obj({
    'field': text(200), 'operator': enum('= != > >= < <= ilike in'),
    'value': {'type': ['string', 'number', 'boolean', 'null', 'array'], 'maxItems': 16,
              'items': {'type': ['string', 'number', 'boolean'], 'maxLength': 200}},
})
TABLE_QUERY_SCHEMA = {**obj({
    'filter': {**obj({
        'connector': {'type': 'string', 'enum': ['&', '|']},
        'conditions': array(obj({
            'field': text(200),
            'operator': {'type': 'string', 'enum': ['=', '!=', '>', '>=', '<', '<=', 'ilike', 'not ilike']},
            'value': {'type': ['string', 'number', 'boolean', 'null'], 'maxLength': 1000},
        }), 20),
    }), 'type': ['object', 'null']},
    'sort': {**obj({
        'column': {'type': 'integer', 'minimum': 0, 'maximum': 19},
        'direction': enum('asc desc'),
    }), 'type': ['object', 'null']},
}), 'type': ['object', 'null'], 'description': 'Consulta de una tabla usual. Índice de orden según table_columns, empezando en 0; null conserva una consulta anterior.'}
COMPARISON_SCHEMA = {**obj({
    'source_id': {'type': 'integer', 'minimum': 1},
    'dimension': text(200), 'measure': text(200), 'aggregation': enum('count sum avg min max value'),
    'label': text(160), 'base_label': text(160), 'conditions': array(CONDITION_SCHEMA, 12),
}), 'type': ['object', 'null']}


PLAN_SCHEMA = obj({
    'reply': text(6000),
    'choices': array(obj({'label': text(70), 'request': text(600)}), 3),
    'assumptions': array(text(220), 4),
    'new_page': {'type': 'boolean'},
    'page_name': text(100),
    'page_background_color': text(7),
    'calculations': array(obj({
        'source_id': {'type': 'integer'}, 'path': text(80), 'label': text(),
        'calculation_kind': enum('column measure'), 'result_type': enum('float integer char boolean date'),
        'formula': text(3000),
    }), 6),
    'visuals': array(obj({
        'id': {'type': 'integer', 'minimum': 0},
        'appearance_only': {'type': 'boolean'},
        'name': text(), 'source_id': {'type': 'integer'},
        'type': enum('kpi bar horizontal_bar line area pie doughnut radar polar_area table filter world_map financial_statement measure_matrix'),
        'reuse_widget_id': {'type': 'integer', 'minimum': 0},
        'matrix_date_field': text(200),
        'finance_metric': {'type': 'string', 'enum': [
            '', 'credit_sales', 'ar_opening', 'ar_closing', 'ar_average', 'ar_turnover', 'ar_days',
            'ar_current', 'ar_overdue', 'ar_cutoff', 'ar_age_1_30', 'ar_age_31_60',
            'ar_age_61_90', 'ar_age_91_plus', 'ar_aging', 'ar_aging_trend', 'ar_detail',
        ]},
        'finance_compare': enum('none previous_year two_cutoffs'),
        'finance_cutoff_date': text(10),
        'finance_second_cutoff_date': text(10),
        'dimension': text(200), 'measure': text(200), 'series': text(200),
        'aggregation': enum('count sum avg min max value'),
        'date_interval': enum('day week month quarter year'),
        'limit': {'type': 'integer', 'minimum': 0, 'maximum': 10000},
        'bar_mode': enum('grouped stacked percent'), 'span': enum('3 4 6 8 12'),
        'layout': LAYOUT_SCHEMA,
        'appearance': APPEARANCE_SCHEMA,
        'comparison': COMPARISON_SCHEMA,
        'color': text(7), 'background_color': text(7), 'text_color': text(7),
        'number_units': enum('none auto thousands millions billions trillions'),
        'filter_style': enum('chips dropdown list'), 'filter_multi': {'type': 'boolean'},
        'map_level': enum('countries cities'), 'city_field': text(200),
        'table_mode': enum('grouped records'),
        'table_query': TABLE_QUERY_SCHEMA,
        'table_columns': array(obj({
            'field': text(200), 'label': text(), 'aggregation': enum('group count sum avg min max value'),
        }), 20),
        'matrix_rows': array(obj({'field': text(200), 'label': text(), 'kind': enum('section line total result'),
                                  'aggregation': enum('count sum avg min max value'), 'sign': {'type': 'integer', 'enum': [-1, 1]}}), 40),
        'conditions': array(CONDITION_SCHEMA, 12),
    }), 12),
})


def validate(value, schema=PLAN_SCHEMA, path='propuesta'):
    """Validate the small schema vocabulary above without another dependency."""
    types = schema['type'] if isinstance(schema['type'], list) else [schema['type']]
    matches = {
        'object': isinstance(value, dict), 'array': isinstance(value, list),
        'string': isinstance(value, str), 'boolean': type(value) is bool,
        'integer': type(value) is int,
        'number': type(value) is int or type(value) is float and math.isfinite(value), 'null': value is None,
    }
    if not any(matches[kind] for kind in types):
        raise ValidationError(_('Tipo de valor no válido en %s.', path))
    if 'enum' in schema and value not in schema['enum']:
        raise ValidationError(_('Opción no admitida en %s.', path))
    if value is not None and ('minimum' in schema and value < schema['minimum'] or 'maximum' in schema and value > schema['maximum']):
        raise ValidationError(_('Cantidad fuera del rango permitido en %s.', path))
    if isinstance(value, dict):
        if set(value) != set(schema['properties']):
            raise ValidationError(_('La estructura no coincide con los campos permitidos en %s.', path))
        for key, item in value.items():
            validate(item, schema['properties'][key], f'{path}.{key}')
    elif isinstance(value, list):
        if len(value) > schema['maxItems']:
            raise ValidationError(_('Hay demasiados elementos en %s.', path))
        for index, item in enumerate(value):
            validate(item, schema['items'], f'{path}[{index}]')
    elif isinstance(value, str) and len(value) > schema.get('maxLength', 10000):
        raise ValidationError(_('El texto es demasiado largo en %s.', path))
