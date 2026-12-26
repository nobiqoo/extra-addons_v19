"""Monthly tracking of targets, actuals and cumulative performance."""

from collections import defaultdict
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import date_utils, format_date

from .bi_dashboard import CANVAS_WIDTH


PROGRESS_FIELDS = {'mes': 'date', 'meta': 'float', 'ejecucion': 'float'}
PA_TABLE_CODE = 'pa_vinculados_toneladas'
PA_TITLE = 'PA Vinculados / Toneladas'


class BiPresentationProgressRow(models.Model):
    _inherit = 'bi.reference.row'

    @api.constrains('values', 'table_id')
    def _check_pa_months(self):
        for table in self.table_id.filtered(lambda item: item.code == PA_TABLE_CODE):
            month_keys = set()
            for row in table.row_ids:
                month = fields.Date.to_date(row._raw_values().get('mes'))
                if not month or month.day != 1 or month in month_keys:
                    raise ValidationError(_('Registre una sola fila por mes, con fecha del primer día.'))
                month_keys.add(month)


def _sum_present(values):
    numbers = [value for value in values if value is not None]
    return sum(numbers) if numbers else None


def _compliance(actual, target):
    return actual / target if actual is not None and target else None


class BiPresentationProgress(models.Model):
    _inherit = 'bi.dashboard.widget'

    presentation_progress = fields.Boolean(string='Seguimiento mensual de metas y ejecución')

    @api.constrains('presentation_progress', 'widget_type', 'data_source_id')
    def _check_presentation_progress(self):
        for widget in self.filtered('presentation_progress'):
            table = widget.data_source_id.reference_table_id
            columns = {column['key']: column['type'] for column in (table.columns or [])}
            if (widget.widget_type != 'table' or table.date_key != 'mes'
                    or any(columns.get(key) != kind for key, kind in PROGRESS_FIELDS.items())):
                raise ValidationError(_('El seguimiento mensual requiere una tabla manual con Mes, Meta y Ejecución.'))

    def _table_payload(self, Model, domain):
        if not self.presentation_progress:
            return super()._table_payload(Model, domain)
        self._check_presentation_progress()
        tonnage = self.data_source_id.reference_table_id.code == PA_TABLE_CODE

        definitions = [
            (_('Mes'), False, False, 'values.mes'),
            (_('Meta mensual (ton)') if tonnage else _('Meta mensual'), True, False, 'values.meta'),
            (_('Ejecución mensual (ton)') if tonnage else _('Ejecución mensual'), True, False, 'values.ejecucion'),
            (_('Cumplimiento mensual'), True, True, False),
            (_('Meta acumulada'), True, False, False),
            (_('Ejecución acumulada'), True, False, False),
            (_('Cumplimiento acumulado'), True, True, False),
        ]
        columns = []
        for index, (label, numeric, percentage, path) in enumerate(definitions):
            columns.append({
                'key': f'c{index}', 'label': label, 'numeric': numeric,
                'currency': self.currency_field if numeric and not percentage else False,
                'value_unit': 'ratio_percent' if percentage else 'none',
                'width': 0, 'number_units': 'none' if percentage else 'inherit',
                'decimal_places': 2 if tonnage else 1, 'field_path': path,
            })

        months = defaultdict(list)
        for record in Model.search(domain):
            values = record._raw_values()
            if values.get('mes'):
                month = fields.Date.to_date(values['mes']).replace(day=1)
                months[month].append((record.id, values.get('meta'), values.get('ejecucion')))

        rows = []
        cumulative_target = cumulative_actual = target_through_last_actual = None
        date_format = 'LLLL' if tonnage and len({month.year for month in months}) == 1 else 'LLLL yyyy' if tonnage else 'MMM yyyy'
        for month, entries in sorted(months.items()):
            month_target = _sum_present(entry[1] for entry in entries)
            month_actual = _sum_present(entry[2] for entry in entries)
            cumulative_target = _sum_present((cumulative_target, month_target))
            cumulative_actual = _sum_present((cumulative_actual, month_actual))
            if month_actual is not None:
                target_through_last_actual = cumulative_target

            cells = [
                format_date(self.env, month, date_format=date_format).capitalize(),
                month_target, month_actual, _compliance(month_actual, month_target),
                cumulative_target, cumulative_actual if month_actual is not None else None,
                _compliance(cumulative_actual, cumulative_target) if month_actual is not None else None,
            ]
            row = self._table_row(cells, [('id', 'in', [entry[0] for entry in entries])], columns)
            row['filter_domain'] = [
                ('values.mes', '>=', fields.Date.to_string(month)),
                ('values.mes', '<=', fields.Date.to_string(date_utils.end_of(month, 'month'))),
            ]
            rows.append(row)

        if rows:
            cells = [
                _('Total') if tonnage else _('Total del período'),
                cumulative_target, cumulative_actual, _compliance(cumulative_actual, cumulative_target),
                target_through_last_actual, cumulative_actual, _compliance(cumulative_actual, target_through_last_actual),
            ]
            rows.append({**self._table_row(cells, [], columns), 'is_total': True})
        return {
            'presentation_progress': True,
            'pa_tonnage': tonnage,
            'table_mode': self.table_mode, 'columns': columns, 'rows': rows, 'value': cumulative_actual,
        }


def build_pa_progress(dashboard):
    """Create a tonnage source and reuse the standard monthly sheet on upgrade."""
    table = dashboard.reference_table_ids.filtered(lambda item: item.code == PA_TABLE_CODE)
    if not table:
        targets = (105, 110, 115, 120, 124, 128, 132, 135, 140, 142, 145, 150)
        actuals = (101.8, 112.3, 108.6, 124.5, 120.2, 133.7, 129.4, 142.1)
        result = dashboard.save_reference_table(dashboard.id, {
            'name': _(PA_TITLE),
            'code': PA_TABLE_CODE,
            'date_key': 'mes',
            'columns': [
                {'key': 'mes', 'label': _('Mes'), 'type': 'date'},
                {'key': 'meta', 'label': _('Meta mensual (ton)'), 'type': 'float'},
                {'key': 'ejecucion', 'label': _('Ejecución mensual (ton)'), 'type': 'float'},
            ],
            'rows': [
                {'mes': date(2026, month, 1).isoformat(), 'meta': target,
                 'ejecucion': actuals[month - 1] if month <= len(actuals) else None}
                for month, target in enumerate(targets, 1)
            ],
        })
        table = dashboard.env['bi.reference.table'].browse(result['table']['id'])
    source = table.source_id
    if dashboard.widget_ids.filtered(lambda widget: widget.presentation_progress and widget.data_source_id == source):
        return

    source_fields = {field.reference_key: field for field in source.field_ids if field.reference_key}
    columns = [
        {'field_id': source_fields[key].id, 'aggregation': aggregate}
        for key, aggregate in (('mes', 'group'), ('meta', 'sum'), ('ejecucion', 'sum'))
    ]
    table_values = {
        'data_source_id': source.id, 'name': _(PA_TITLE), 'table_columns': columns,
        'currency_field': False, 'number_units': 'none', 'decimal_places': 2,
    }
    instructions = _(
        'Registre la meta y la ejecución mensual en toneladas desde Datos manuales. '
        'El cumplimiento acumulado compara la meta y la ejecución hasta el último mes registrado.'
    )
    legacy_widgets = dashboard.widget_ids.filtered(
        lambda widget: widget.presentation_progress
        and widget.page_id.name in {'Metas y ejecución', _('Metas y ejecución')}
        and not widget.page_id.is_locked
        and widget.data_source_id.reference_table_id.code == 'demo_comercial_mensual'
        and widget.name == _('Metas y ejecución mensual · %s en millones', widget.currency_field)
        and not (widget.dimension_field_id or widget.measure_field_id or widget.series_field_id)
    )
    if len(legacy_widgets) == 1:
        widget = legacy_widgets
        widget.page_id.name = _(PA_TITLE)
        widget.write(table_values)
        note = dashboard.widget_ids.filtered(
            lambda item: item.page_id == widget.page_id and item.widget_type == 'text'
            and item.name in {'Seguimiento de metas', _('Seguimiento de metas')}
            and item.text_content == _(
                'Datos ficticios editables en Datos manuales. El total mensual incluye el plan del período visible. '
                'El total acumulado compara la meta y la ejecución hasta el último mes con ejecución registrada.'
            )
        )
        note.write({'text_content': instructions, 'data_source_id': source.id})
        return

    page = dashboard.env['bi.dashboard.page'].create({
        'dashboard_id': dashboard.id, 'name': _(PA_TITLE),
        'sequence': max(dashboard.page_ids.mapped('sequence'), default=0) + 10,
        'background_color': '#edf4f6',
    })
    common = {
        'dashboard_id': dashboard.id, 'page_id': page.id, 'data_source_id': source.id,
        'layout_positioned': True, 'layout_x': 16, 'layout_width': CANVAS_WIDTH - 32, 'span': '12',
    }
    dashboard.env['bi.dashboard.widget'].create([
        {
            **common, 'sequence': 10, 'widget_type': 'text', 'name': _('Seguimiento de metas'),
            'text_content': instructions,
            'layout_y': 16, 'layout_height': 102,
            'background_color': '#13464f', 'border_color': '#13464f', 'text_color': '#ffffff',
            'font_size': 16,
        },
        {
            **common, **table_values, 'sequence': 20, 'widget_type': 'table',
            'presentation_progress': True, 'table_mode': 'grouped',
            'limit': 0, 'layout_y': 134, 'layout_height': 470,
            'table_font_size': 13, 'table_cell_padding': 7, 'table_fit_width': True,
            'background_color': '#ffffff', 'border_color': '#b9d0d2', 'color': '#127166',
        },
    ])
