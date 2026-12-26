"""Receivables presentation backed by the company's posted journal items."""
from odoo import _

from .bi_dashboard import CANVAS_WIDTH


_NAVY = '#163658'
_GREEN = '#13705E'
_WINE = '#A0264A'
_GAP = 16
_CONTENT_WIDTH = CANVAS_WIDTH - 2 * _GAP

_LEGACY_NOTES = (
    'En Datos manuales, abre Saldos de cartera por corte. Registra la fecha de cierre mensual, '
    'los días de mora y el saldo en pesos. Usa 0 días para cartera vigente. '
    'Las tarjetas toman el último corte disponible dentro del período filtrado.'
)
_LEDGER_NOTES = (
    'La cartera se calcula con las partidas por cobrar registradas en Contabilidad. '
    'Cada corte reconstruye los saldos pendientes a partir de las conciliaciones y clasifica la mora por vencimiento. '
    'Usa Hasta para cambiar el corte y Desde para ajustar el inicio de la evolución mensual.'
)
_LEGACY_GROUP = (
    'IF(ISBLANK([values.dias_mora]), "Sin clasificar", '
    'IF([values.dias_mora] <= 0, "Vigente", '
    'IF([values.dias_mora] <= 12, "Mora temprana (1–12 días)", "Mora ordinaria (13+ días)")))'
)
_LEGACY_BALANCES = {
    'saldo_total_corte': ('ar_aging', ''),
    'saldo_vigente_corte': ('ar_current', '[values.dias_mora] <= 0'),
    'saldo_vencido_corte': ('ar_overdue', '[values.dias_mora] > 0'),
    'saldo_1_30': ('ar_age_1_30', '[values.dias_mora] > 0, [values.dias_mora] <= 30'),
    'saldo_31_60': ('ar_age_31_60', '[values.dias_mora] > 30, [values.dias_mora] <= 60'),
    'saldo_61_90': ('ar_age_61_90', '[values.dias_mora] > 60, [values.dias_mora] <= 90'),
    'saldo_desde_91': ('ar_age_91_plus', '[values.dias_mora] > 90'),
}


def cartera_description():
    return _('Indicadores históricos de cartera calculados con las partidas registradas en Contabilidad de la compañía.')


def _tile_row(titles, y, height):
    """Make a row whose first and last cards align with the history graph."""
    width = _CONTENT_WIDTH - _GAP * (len(titles) - 1)
    for index, options in enumerate(titles):
        left = width * index // len(titles)
        right = width * (index + 1) // len(titles)
        yield {
            'layout_x': _GAP + left + index * _GAP,
            'layout_y': y,
            'layout_width': right - left,
            'layout_height': height,
            **options,
        }


def _balance_tile(title, metric, color, background='#FFFFFF'):
    return {'name': title, 'widget_type': 'kpi', 'finance_metric': metric, 'number_units': 'millions',
            'color': color, 'background_color': background}


def build_cartera(dashboard):
    """Install actual-data visuals. Accounting ACLs and company scopes apply at read time."""
    source = dashboard.env.ref('odone_bi_dashboard.source_finance_book')
    summary = dashboard.page_ids[:1]
    summary.write({'name': _('Resumen y evolución'), 'sequence': 10, 'background_color': '#F0F5FA'})
    detail = dashboard.env['bi.dashboard.page'].create({
        'name': _('Detalle mensual'), 'sequence': 20,
        'dashboard_id': dashboard.id, 'background_color': '#F0F5FA',
    })
    totals = (
        _balance_tile(_('Cartera total'), 'ar_aging', _NAVY),
        _balance_tile(_('Cartera vigente'), 'ar_current', _GREEN, '#F4FBF7'),
        _balance_tile(_('Cartera vencida'), 'ar_overdue', _WINE, '#FCF5F7'),
        {'name': _('Último corte disponible'), 'widget_type': 'kpi', 'finance_metric': 'ar_cutoff', 'color': _NAVY},
    )
    ages = (
        _balance_tile(_('Mora de 1 a 30 días'), 'ar_age_1_30', '#8A480C'),
        _balance_tile(_('Mora de 31 a 60 días'), 'ar_age_31_60', '#A54D20'),
        _balance_tile(_('Mora de 61 a 90 días'), 'ar_age_61_90', '#9A3147'),
        _balance_tile(_('Mora de más de 90 días'), 'ar_age_91_plus', _WINE, '#FCF5F7'),
    )
    timeline = {
        'name': _('Evolución del saldo a cierre de mes'), 'widget_type': 'line', 'finance_metric': 'ar_aging_trend',
        'number_units': 'millions', 'color': _WINE, 'line_width': 3, 'smooth_line': False, 'show_legend': True,
    }
    notes = {
        'name': _('Origen de la cartera'), 'widget_type': 'text', 'text_content': _(_LEDGER_NOTES),
    }
    detail_table = {'name': _('Partidas pendientes al corte'), 'widget_type': 'table', 'finance_metric': 'ar_detail',
                    'table_mode': 'records'}
    layouts = [
        (summary, [
            *_tile_row(totals, 16, 120),
            *_tile_row(ages, 152, 112),
            *_tile_row([timeline], 280, 400),
        ]),
        (detail, [
            *_tile_row([notes], 16, 128),
            *_tile_row([detail_table], 160, 498),
        ]),
    ]
    dashboard.env['bi.dashboard.widget'].create([
        {
            'dashboard_id': dashboard.id, 'data_source_id': source.id, 'page_id': page.id,
            'sequence': index * 10, 'layout_positioned': True, 'limit': 0,
            'border_color': '#D6E2ED', 'border_radius': 12, 'finance_compare': 'none',
            'decimal_places': 0, 'show_legend': False,
            **values,
        }
        for page, visuals in layouts
        for index, values in enumerate(visuals, 1)
    ])


def _legacy_metric(widget, fields_by_path):
    measure = widget.measure_field_id
    dimension = widget.dimension_field_id
    series = widget.series_field_id
    latest = fields_by_path.get('ultimo_corte')
    has_latest = latest and latest.formula == 'MAX([values.corte])'
    if widget.widget_type == 'kpi' and widget.aggregation == 'value' and measure and not (dimension or series):
        if has_latest and measure == latest:
            return 'ar_cutoff'
        if not has_latest or measure.path not in _LEGACY_BALANCES:
            return None
        metric, age_predicate = _LEGACY_BALANCES[measure.path]
        predicates = '[values.corte] = [ultimo_corte]'
        if age_predicate:
            predicates += ', ' + age_predicate
        if measure.formula == f'IF(COUNTROWS() > 0, CALCULATE(SUM([values.saldo]), {predicates}), BLANK())':
            return metric
    if (widget.widget_type == 'line' and widget.aggregation == 'sum' and widget.date_interval == 'month'
            and measure.path == 'values.saldo' and dimension.path == 'values.corte'
            and series.path == 'grupo_cartera' and series.formula == _LEGACY_GROUP):
        return 'ar_aging_trend'
    if widget.widget_type == 'table' and widget.table_mode == 'records' and not (measure or dimension or series):
        group = fields_by_path.get('grupo_cartera')
        if not group or group.formula != _LEGACY_GROUP:
            return None
        paths = ('values.corte', 'grupo_cartera', 'values.dias_mora', 'values.saldo')
        labels = (_('Fecha de corte'), _('Grupo de cartera'), _('Días de mora del tramo'), _('Saldo en COP'))
        if all(path in fields_by_path for path in paths) and widget.table_columns == [
            {'field_id': fields_by_path[path].id, 'label': label, 'aggregation': 'group'}
            for path, label in zip(paths, labels)
        ]:
            return 'ar_detail'
    return None


def migrate_cartera_demo(dashboard):
    """Rebind the known generated visuals in place. Keep manual sources and edits."""
    table = dashboard.reference_table_ids.filtered(lambda item: item.code == 'cartera_presentacion')
    if not table or (dashboard.scope_enabled and table.source_id in dashboard.scope_ids.source_id):
        return False
    source = dashboard.env.ref('odone_bi_dashboard.source_finance_book')
    legacy = table.source_id
    fields_by_path = {field.path: field for field in legacy.field_ids}
    stock = dashboard.widget_ids.filtered(lambda widget: (
        widget.data_source_id == legacy and not widget.page_id.is_locked and not widget.finance_metric
        and widget.create_date == table.create_date and not widget.payroll_metric and not widget.comparison_spec
        and not widget.table_query
        and widget._parsed_domain().is_true() and not (widget.visual_filter or {}).get('conditions')
    ))
    changed = False
    for widget in stock:
        values = {'data_source_id': source.id}
        if widget.widget_type == 'text' and widget.text_content == _(_LEGACY_NOTES):
            values['text_content'] = _(_LEDGER_NOTES)
            if widget.name == _('Cómo editar la base de cartera'):
                values['name'] = _('Origen de la cartera')
        else:
            metric = _legacy_metric(widget, fields_by_path)
            if not metric:
                continue
            values.update({'finance_metric': metric, 'finance_compare': 'none', 'measure_field_id': False,
                           'dimension_field_id': False, 'series_field_id': False, 'aggregation': 'count',
                           'currency_field': False})
            if metric == 'ar_detail':
                values['table_columns'] = False
                if widget.name == _('Saldos por corte y tramo · COP'):
                    values['name'] = _('Partidas pendientes al corte')
        widget.write(values)
        changed = True
    if changed and dashboard.description == _('Administre los valores en Datos manuales y consulte los indicadores por período.'):
        dashboard.description = cartera_description()
    return changed
