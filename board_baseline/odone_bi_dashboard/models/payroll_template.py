"""Editable payroll dashboard with Odoo metrics and manual targets."""
from odoo import _

from .bi_dashboard import CANVAS_WIDTH


def _visual(name, metric, kind='kpi', *, unit='none', currency=False, decimals=0, **options):
    values = {
        'name': name,
        'payroll_metric': metric,
        'widget_type': kind,
        'value_unit': unit,
        'currency_field': currency,
        'decimal_places': decimals,
        'show_legend': kind in {'doughnut', 'line', 'bar'},
    }
    return {**values, **options}


def _payroll_sheets(currency):
    ratio = 'ratio_percent'
    return (
        (_('Rotación y dotación'), (
            (
                _visual(_('Dotación inicial'), 'opening'),
                _visual(_('Dotación al cierre'), 'closing'),
                _visual(_('Dotación promedio'), 'headcount', decimals=1),
                _visual(_('Retiros'), 'exits'),
            ),
            (
                _visual(_('Rotación total'), 'turnover', unit=ratio, decimals=1),
                _visual(_('Rotación voluntaria'), 'voluntary', unit=ratio, decimals=1),
                _visual(_('Rotación involuntaria'), 'involuntary', unit=ratio, decimals=1),
            ),
            (_visual(_('Rotación mensual frente a la meta'), 'turnover_trend', 'line',
                     unit=ratio, decimals=1),),
        )),
        (_('Jornada y ausentismo'), (
            (
                _visual(_('Días de ausencia'), 'absence_days', unit='days', decimals=1),
                _visual(_('Días programados'), 'scheduled_days', unit='days', decimals=1),
                _visual(_('Tasa de ausentismo'), 'absence_rate', unit=ratio, decimals=1),
            ),
            (
                _visual(_('Horas extra'), 'overtime', unit='hours', decimals=1),
                _visual(_('Horas ordinarias programadas'), 'ordinary_hours', unit='hours', decimals=1),
                _visual(_('Tasa de horas extra'), 'overtime_rate', unit=ratio, decimals=1),
            ),
            (
                _visual(_('Ausentismo por departamento'), 'absence_department', 'horizontal_bar',
                        unit=ratio, decimals=1),
                _visual(_('Horas extra por departamento'), 'overtime_department', 'horizontal_bar',
                        unit='hours', decimals=1, color='#9c4e21'),
            ),
        )),
        (_('Costo de nómina'), (
            (
                _visual(_('Costo registrado en nómina'), 'cost', currency=currency, number_units='auto'),
                _visual(_('Costo por empleado'), 'cost_per_employee', currency=currency, number_units='auto'),
                _visual(_('Factor sobre salario básico'), 'burden', unit=ratio, decimals=2),
            ),
            (
                _visual(_('Costo por departamento'), 'cost_department', 'horizontal_bar',
                        currency=currency, number_units='auto', decimals=1),
                _visual(_('Participación por departamento'), 'cost_share', 'horizontal_bar',
                        unit=ratio, decimals=1),
            ),
            (_visual(_('Detalle de costos'), 'cost_detail', 'table', currency=currency, decimals=2),),
        )),
        (_('Presupuesto y composición'), (
            (
                _visual(_('Presupuesto de nómina'), 'budget', currency=currency, number_units='auto'),
                _visual(_('Variación frente al presupuesto'), 'budget_variance', unit=ratio, decimals=1),
            ),
            (_visual(_('Costo real y presupuesto por mes'), 'cost_vs_budget', 'bar',
                     currency=currency, number_units='auto', decimals=1),),
            (
                _visual(_('Variación por departamento'), 'variance_department', 'horizontal_bar',
                        unit=ratio, decimals=1),
                _visual(_('Composición del costo'), 'cost_composition', 'horizontal_bar',
                        currency=currency, number_units='auto', decimals=1),
            ),
            ({
                'name': _('Registrar metas y presupuesto'),
                'widget_type': 'text',
                'text_content': _(
                    'Abra Datos manuales y seleccione Metas y presupuesto de nómina. '
                    'Use el primer día del mes y el nombre exacto del departamento. '
                    'Deje el departamento vacío para una meta o presupuesto general. '
                    'Ingrese 3 para una meta de rotación del 3 %% y registre el presupuesto en %(currency)s.',
                    currency=currency,
                ),
            },),
        )),
        (_('Otros indicadores'), (
            (
                _visual(_('Rotación temprana'), 'early_turnover', unit=ratio, decimals=1),
                _visual(_('Antigüedad promedio'), 'tenure', unit='days', decimals=1),
                _visual(_('Tiempo medio para cubrir vacantes'), 'cover_days', unit='days', decimals=1),
            ),
            (
                _visual(_('Novedades de nómina'), 'novelties'),
                _visual(_('Costo de nómina sobre ingresos'), 'payroll_income_ratio', unit=ratio, decimals=1),
            ),
            (_visual(_('Novedades de nómina por mes'), 'novelties_trend', 'line'),),
        )),
    )


def build_payroll_pages(dashboard, source):
    pages = dashboard.env['bi.dashboard.page']
    widgets = dashboard.env['bi.dashboard.widget']
    gap = 16
    grid_width = CANVAS_WIDTH - gap
    heights = {'kpi': 124, 'table': 368, 'text': 118}
    for page_index, (name, rows) in enumerate(_payroll_sheets(dashboard.company_id.currency_id.name)):
        page_values = {'name': name, 'sequence': 10 * (page_index + 1), 'background_color': '#f4f7fb'}
        if page_index == 0:
            page = dashboard.page_ids[:1]
            page.write(page_values)
        else:
            page = pages.create({'dashboard_id': dashboard.id, **page_values})
        y = gap
        widget_values = []
        for row in rows:
            row_height = max(heights.get(visual['widget_type'], 320) for visual in row)
            for index, visual in enumerate(row):
                start = grid_width * index // len(row)
                end = grid_width * (index + 1) // len(row)
                widget_values.append({
                    'dashboard_id': dashboard.id,
                    'page_id': page.id,
                    'data_source_id': source.id,
                    'sequence': 10 * (len(widget_values) + 1),
                    'layout_positioned': True,
                    'layout_x': gap + start,
                    'layout_y': y,
                    'layout_width': end - start - gap,
                    'layout_height': row_height,
                    'limit': 0,
                    'color': '#165779',
                    **visual,
                })
            y += row_height + gap
        widgets.create(widget_values)
