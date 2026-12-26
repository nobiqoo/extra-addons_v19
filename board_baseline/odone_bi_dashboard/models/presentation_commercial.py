"""Commercial presentation template with editable, illustrative data."""
from datetime import date

from odoo import _


MONTHLY_TABLE_CODE = 'demo_comercial_mensual'
MONTHS = (
    'Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio',
    'Julio', 'Agosto', 'Septiembre', 'Octubre', 'Noviembre', 'Diciembre',
)
PROJECTION_MILLIONS = (1860, 1940, 1975, 2030, 2070, 2100, 2120, 2160, 2190, 2230, 2250, 2320)
EXECUTION_MILLIONS = (1834, 2011, 1941, 2105, 2134, 1993, 2060, 2240)
CLOSED_MONTH_DETAIL = (
    ('Servicios', 'Bogotá', 'Alicia Soto', 'Distribuciones Alba', 'Canal Central', 6, 340),
    ('Equipos', 'Medellín', 'Bruno Núñez', 'Comercial Horizonte', 'Canal Oriente', 8, 425),
    ('Suministros', 'Cali', 'María Rojas', 'Comercial Mirador', 'Canal Sierra', 7, 387),
    ('Servicios', 'Bogotá', 'Alicia Soto', 'Logística del Centro', 'Canal Norte', 11, 451),
    ('Equipos', 'Barranquilla', 'Bruno Núñez', 'Grupo Prado', 'Canal Costero', 12, 495),
    ('Suministros', 'Medellín', 'María Rojas', 'Comercial Altavista', 'Canal Oriente', 8, 377),
    ('Equipos', 'Bogotá', 'Alicia Soto', 'Distribuciones Alba', 'Canal Norte', 10, 410),
    ('Servicios', 'Medellín', 'Bruno Núñez', 'Comercial Horizonte', 'Canal Central', 9, 465),
)
DETAIL_KEYS = (
    'linea_top', 'ciudad_top', 'gestor_top', 'cliente_local', 'cliente_canal', 'nuevos_clientes', 'pipeline',
)


def _reference_source(dashboard, name, code, columns, rows):
    result = dashboard.save_reference_table(dashboard.id, {
        'name': name,
        'code': code,
        'date_key': 'mes',
        'columns': [{'key': key, 'label': label, 'type': kind} for key, label, kind in columns],
        'rows': rows,
    })
    source = dashboard.env['bi.data.source'].browse(result['table']['source_id'])
    return source, {field.reference_key: field for field in source.field_ids if field.reference_key}


def _create_measure(source, path, label, formula, result_type='float'):
    return source.env['bi.data.source.field'].create({
        'source_id': source.id,
        'path': path,
        'label': label,
        'formula': formula,
        'role': 'measure',
        'result_type': result_type,
        'calculation_kind': 'measure',
        'owner_id': source.env.uid,
    })


def build_commercial_demo(dashboard):
    """Build the cover and return the common monthly source for other pages."""
    currency = dashboard.company_id.currency_id.name or dashboard.env.company.currency_id.name
    detail_columns = (
        ('linea_top', _('Línea destacada'), 'char'),
        ('ciudad_top', _('Ciudad destacada'), 'char'),
        ('gestor_top', _('Gestor destacado'), 'char'),
        ('cliente_local', _('Cliente destacado'), 'char'),
        ('cliente_canal', _('Cliente destacado de canal'), 'char'),
        ('nuevos_clientes', _('Clientes nuevos'), 'integer'),
        ('pipeline', _('Oportunidades abiertas'), 'float'),
    )
    date_column = ('mes', _('Fecha del mes'), 'date')
    months = [date(2026, index, 1).isoformat() for index in range(1, len(MONTHS) + 1)]
    rows = []
    for index, (month_date, month_name, planned) in enumerate(zip(months, MONTHS, PROJECTION_MILLIONS)):
        row = {'mes': month_date, 'mes_nombre': month_name, 'meta': planned * 1_000_000}
        if index < len(EXECUTION_MILLIONS):
            row['ejecucion'] = EXECUTION_MILLIONS[index] * 1_000_000
            row.update(zip(DETAIL_KEYS, CLOSED_MONTH_DETAIL[index]))
            row['pipeline'] *= 1_000_000
        rows.append(row)
    source, data_fields = _reference_source(
        dashboard, _('Resultados y metas por mes'), MONTHLY_TABLE_CODE,
        (date_column, ('mes_nombre', _('Mes'), 'char'), ('meta', _('Meta mensual'), 'float'),
         ('ejecucion', _('Ejecución mensual'), 'float'), *detail_columns),
        rows,
    )

    measures = [
        ('com_corte', _('Mes con última ejecución en el rango'),
         'MAX(IF(NOT(ISBLANK([values.ejecucion])), [values.mes], BLANK()))', 'date'),
        ('com_nombre_corte', _('Último mes con ejecución'),
         'CALCULATE(SELECTEDVALUE([values.mes_nombre]), [values.mes] = [com_corte])', 'char'),
    ]
    for key, title, column in (
        ('com_real', _('Ejecución del mes'), 'ejecucion'),
        ('com_meta', _('Meta del mes'), 'meta'),
        ('com_real_acum', _('Ejecución acumulada'), 'ejecucion'),
        ('com_meta_acum', _('Meta acumulada'), 'meta'),
    ):
        cutoff = ('YEAR([values.mes]) = YEAR([com_corte]), [values.mes] <= [com_corte]'
                  if key.endswith('_acum') else '[values.mes] = [com_corte]')
        measures.append((key, title,
                         f'IF(ISBLANK([com_corte]), BLANK(), CALCULATE(SUM([values.{column}]), {cutoff}))',
                         'float'))
    measures.extend([
        ('com_brecha', _('Brecha del mes'),
         'IF(ISBLANK([com_corte]), BLANK(), [com_real] - [com_meta])', 'float'),
        ('com_cumplimiento', _('Cumplimiento del mes'), 'DIVIDE([com_real], [com_meta], BLANK())', 'float'),
        ('com_cumplimiento_acum', _('Cumplimiento acumulado'), 'DIVIDE([com_real_acum], [com_meta_acum], BLANK())', 'float'),
        ('com_cumplimiento_serie', _('Cumplimiento por mes'),
         'IF(COUNT([values.ejecucion]) = 0, BLANK(), DIVIDE(SUM([values.ejecucion]), SUM([values.meta]), BLANK()))',
         'float'),
    ])
    for key, label, kind in detail_columns:
        measures.append((f'com_{key}', label,
                         f'CALCULATE(SELECTEDVALUE([values.{key}]), [values.mes] = [com_corte])', kind))
    for key, label, formula, kind in measures:
        data_fields[key] = _create_measure(source, key, label, formula, kind)

    chart_source, chart_fields = _reference_source(
        dashboard, _('Meses y series de la gráfica comercial'), 'demo_comercial_series',
        (date_column, ('tipo', _('Serie'), 'char')),
        [{'mes': month, 'tipo': series} for month in months for series in ('Meta', 'Ejecución')],
    )
    chart_value = _create_measure(
        chart_source, 'com_importe_serie', _('Importe por mes y serie'),
        'IF(SELECTEDVALUE([values.tipo]) = "Meta", '
        f'REFSUM("{MONTHLY_TABLE_CODE}", "meta", "mes", SELECTEDVALUE([values.mes])), '
        f'REFSUM("{MONTHLY_TABLE_CODE}", "ejecucion", "mes", SELECTEDVALUE([values.mes])))',
    )
    dashboard.env['bi.source.relationship'].create({
        'dashboard_id': dashboard.id,
        'left_source_id': source.id,
        'left_field_id': data_fields['mes'].id,
        'right_source_id': chart_source.id,
        'right_field_id': chart_fields['mes'].id,
        'direction': 'both',
    })

    page_values = {'name': _('Resumen comercial'), 'sequence': 10, 'background_color': '#edf3f6', 'show_grid': False}
    if len(dashboard.page_ids) == 1 and not dashboard.widget_ids:
        page = dashboard.page_ids
        page.write(page_values)
    else:
        page = dashboard.env['bi.dashboard.page'].create({**page_values, 'dashboard_id': dashboard.id})

    blue, teal, amber = '#21557c', '#136953', '#9b5622'
    widgets = []

    def visual(name, kind, x, y, width, height, **options):
        widgets.append({
            'name': name, 'dashboard_id': dashboard.id, 'page_id': page.id, 'data_source_id': source.id,
            'widget_type': kind, 'sequence': (len(widgets) + 1) * 10, 'color': blue,
            'layout_positioned': True, 'layout_x': x, 'layout_y': y,
            'layout_width': width, 'layout_height': height,
            'background_color': '#ffffff', 'border_color': '#d8e4eb', 'border_radius': 10,
            **options,
        })

    visual(
        _('Presentación comercial'), 'text', 16, 16, 1168, 58,
        text_content=_('Resultados comerciales 2026'),
        background_color='#183449', text_color='#ffffff', font_size=24, show_title=False,
    )
    visual(
        _('Criterio del período'), 'text', 16, 88, 1168, 66,
        text_content=_('Las tarjetas usan el último mes con ejecución del rango seleccionado. '
                       'El acumulado abarca el mismo año desde el primer mes visible hasta ese corte. '
                       'Edite importes y detalles en Datos manuales → Resultados y metas por mes.'),
        text_color='#304c60', font_size=13, show_title=False,
    )
    money, percent = {'currency_field': currency, 'number_units': 'millions', 'decimal_places': 1}, {
        'value_unit': 'ratio_percent', 'decimal_places': 1,
    }

    def cards(keys, y, default_style=None):
        for index, (key, style) in enumerate(keys):
            measure = data_fields[key]
            visual(measure.label, 'kpi', 16 + index * 296, y, 280, 120,
                   measure_field_id=measure.id, aggregation='value', **{**(default_style or {}), **style})

    cards([('com_real', {'color': teal}), ('com_meta', {}), ('com_real_acum', {'color': teal}),
           ('com_meta_acum', {})], 170, money)
    cards([('com_cumplimiento', {**percent, 'color': teal}),
           ('com_cumplimiento_acum', {**percent, 'color': teal}),
           ('com_brecha', {**money, 'color': amber}), ('com_nombre_corte', {'font_size': 15})], 306)
    visual(
        _('Ejecución y meta por mes'), 'bar', 16, 444, 1168, 346,
        data_source_id=chart_source.id, dimension_field_id=chart_fields['mes'].id,
        series_field_id=chart_fields['tipo'].id, measure_field_id=chart_value.id, aggregation='value',
        limit=0, show_values=False, **money,
    )
    visual(
        _('Cumplimiento mensual'), 'line', 16, 806, 1168, 282,
        dimension_field_id=data_fields['mes'].id, measure_field_id=data_fields['com_cumplimiento_serie'].id,
        aggregation='value', limit=0, show_legend=False, show_values=False, color=teal, **percent,
    )
    cards([('com_linea_top', {}), ('com_ciudad_top', {}), ('com_gestor_top', {}),
           ('com_nuevos_clientes', {'decimal_places': 0})], 1104, {'font_size': 13})
    cards([('com_cliente_local', {}), ('com_cliente_canal', {}),
           ('com_pipeline', {**money, 'color': amber})], 1240, {'font_size': 13})
    dashboard.env['bi.dashboard.widget'].create(widgets)
    return source, data_fields
