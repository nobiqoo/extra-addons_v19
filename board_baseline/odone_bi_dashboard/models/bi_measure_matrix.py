"""A report table bound to existing source measures, independent of accounting."""
from dateutil.relativedelta import relativedelta
from datetime import datetime, time

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.fields import Domain


class BiMeasureMatrix(models.Model):
    _inherit = 'bi.dashboard.widget'

    matrix_rows = fields.Json(string='Filas de indicadores', default=list)
    matrix_date_field_id = fields.Many2one('bi.data.source.field', string='Fecha de esta visual', ondelete='restrict')

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('widget_type') == 'measure_matrix':
                vals.setdefault('finance_compare', 'none')
        return super().create(vals_list)

    def _matrix_configuration(self):
        self.ensure_one()
        if not isinstance(self.matrix_rows, list) or not 1 <= len(self.matrix_rows) <= 40:
            raise ValidationError(_('Agregue entre 1 y 40 filas a la tabla de indicadores.'))
        allowed = {field.id: field for field in self.data_source_id._readable_fields()}
        date_field = self.matrix_date_field_id
        if date_field and (date_field.id not in allowed or date_field.field_type not in {'date', 'datetime'}
                           or date_field.calculation_kind != 'field' or not date_field.field_id.sudo().store):
            raise ValidationError(_('Selecciona una fecha disponible de estos datos para el informe.'))
        result = []
        for index, row in enumerate(self.matrix_rows):
            if (not isinstance(row, dict) or set(row) - {'label', 'kind', 'field_id', 'aggregation', 'sign'}
                    or row.get('kind', 'line') not in {'section', 'line', 'total', 'result'}):
                raise ValidationError(_('Revise las filas de la tabla de indicadores.'))
            label, kind = row.get('label', ''), row.get('kind', 'line')
            if not isinstance(label, str) or not label.strip() or len(label) > 160:
                raise ValidationError(_('Cada fila necesita un título de hasta 160 caracteres.'))
            aggregate, field_id, sign = row.get('aggregation', 'value'), row.get('field_id') or False, row.get('sign', 1)
            if type(sign) is not int or sign not in {-1, 1} or field_id and type(field_id) is not int:
                raise ValidationError(_('Seleccione un indicador y un signo válidos.'))
            data_field = allowed.get(field_id)
            if kind != 'section':
                if aggregate not in {'value', 'sum', 'avg', 'min', 'max', 'count'}:
                    raise ValidationError(_('Seleccione una operación válida para el indicador.'))
                if field_id and not data_field or not field_id and aggregate != 'count':
                    raise ValidationError(_('La fila debe usar un campo o cálculo permitido de esta fuente.'))
                if data_field:
                    if data_field.field_type not in {'integer', 'float', 'monetary'} or data_field.role not in {'measure', 'both'}:
                        raise ValidationError(_('La tabla de indicadores necesita medidas numéricas.'))
                    if (aggregate == 'value') != (data_field.calculation_kind == 'measure'):
                        raise ValidationError(_('Use Valor para una medida calculada; use Suma u otra operación para un importe.'))
            result.append({'id': f'matrix_{index}', 'label': label.strip(), 'kind': kind,
                           'field': data_field, 'aggregation': aggregate, 'sign': sign})
        if not any(row['kind'] != 'section' for row in result):
            raise ValidationError(_('Agregue al menos un indicador además de los encabezados.'))
        if self.finance_compare != 'none' and not (date_field or self.data_source_id.date_field_id or self.data_source_id.reference_table_id.date_key):
            raise ValidationError(_('Esta fuente no tiene una fecha para comparar años. Seleccione Sin comparación.'))
        return result

    @api.constrains('matrix_rows', 'widget_type', 'data_source_id', 'finance_compare', 'matrix_date_field_id')
    def _check_matrix(self):
        for widget in self.filtered(lambda item: item.widget_type == 'measure_matrix'):
            widget._matrix_configuration()

    def _query_domain(self, filters, unlinked=None):
        if self.widget_type != 'measure_matrix' or not self.matrix_date_field_id:
            return super()._query_domain(filters, unlinked)
        self._matrix_configuration()
        domain = super()._query_domain({**filters, 'date_from': False, 'date_to': False}, unlinked)
        for key, operator, boundary in [('date_from', '>=', time.min), ('date_to', '<=', time.max)]:
            if filters.get(key):
                value = fields.Date.to_date(filters[key])
                if self.matrix_date_field_id.field_type == 'datetime':
                    value = datetime.combine(value, boundary)
                domain &= Domain(self.matrix_date_field_id.path, operator, value)
        return domain

    def _get_widget_payload(self, filters):
        payload = super()._get_widget_payload(filters)
        if self.widget_type == 'measure_matrix' and self.matrix_date_field_id:
            payload['date_filter_unavailable'] = False
        return payload

    def _measure_matrix_payload(self, filters):
        columns = self._matrix_configuration()
        periods = [('current', dict(filters))]
        if self.finance_compare == 'previous_year':
            today = fields.Date.context_today(self)
            start = fields.Date.to_date(filters.get('date_from')) or today.replace(month=1, day=1)
            end = fields.Date.to_date(filters.get('date_to')) or today
            if start > end:
                raise ValidationError(_('Revise las fechas inicial y final del informe.'))
            periods[0][1].update(date_from=str(start), date_to=str(end))
            periods.append(('previous', {**filters, 'date_from': str(start - relativedelta(years=1)), 'date_to': str(end - relativedelta(years=1))}))
        values, headers = {}, []
        Model = self.env[self.data_source_id.model_name]
        for key, query_filters in periods:
            snapshot = self.with_context(bi_query_filters=query_filters)
            records = Model.search(snapshot._query_domain(query_filters))
            engine = snapshot._formula_engine(records)
            for row in columns:
                if row['kind'] != 'section':
                    value = snapshot._aggregate_field(records, row['field'], row['aggregation'], engine=engine)
                    values[(key, row['id'])] = row['sign'] * value if value is not None else None
            low, high = query_filters.get('date_from'), query_filters.get('date_to')
            if not (self.matrix_date_field_id or self.data_source_id.date_field_id or self.data_source_id.reference_table_id.date_key):
                low = high = False
            headers.append({'key': key, 'label': str(high)[:4] if high else _('Actual'),
                            'period': f'{low or "…"} – {high or "…"}' if low or high else _('Datos disponibles'),
                            'date_from': low or False, 'date_to': high or False})
        rows, section = [], None
        for spec in columns:
            row = {key: spec[key] for key in ('id', 'label', 'kind')}
            if spec['kind'] == 'section':
                row.update(children=[], expanded=True)
                rows.append(row)
                section = row
            else:
                row.update(values=[values[(key, spec['id'])] for key, query in periods], drillable=True, domain=[])
                (section['children'] if section is not None and spec['kind'] != 'result' else rows).append(row)
                if spec['kind'] == 'result':
                    section = None
        return {'rows': rows, 'value': 0, 'finance_columns': headers, 'finance_company': self.data_source_id.name,
                'finance_note': _('Cada fila usa su indicador seleccionado. Los totales conservan la fórmula del cálculo; no se suman automáticamente porcentajes ni ratios.')}
