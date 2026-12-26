import json
import re
import unicodedata
from functools import lru_cache

from odoo import api, models, _
from odoo.exceptions import ValidationError
from odoo.tools import file_open
from odoo.fields import Domain

from .formula_engine import FormulaEngine


def normalized_country(value):
    return ''.join(char for char in unicodedata.normalize('NFKD', str(value or '').strip().casefold())
                   if not unicodedata.combining(char))


def normalized_city(value):
    return re.sub(r'[^a-z0-9]', '', normalized_country(value))


@lru_cache(maxsize=1)
def municipality_catalog():
    with file_open('odone_bi_dashboard/static/src/data/colombia_cities.json', 'r') as source:
        data = json.load(source)
    by_code = {city['code']: city for city in data['cities']}
    by_name, departments = {}, {}
    for city in data['cities']:
        by_name.setdefault(normalized_city(city['name']), []).append(city)
        departments[normalized_city(city['department'])] = city['department_code']
    for alias, code in {'bogota': '11001', 'santafedebogota': '11001', 'bogotadistritocapital': '11001',
                        'cartagena': '13001', 'cali': '76001', 'santiagodecali': '76001', 'cucuta': '54001'}.items():
        if code in by_code:
            by_name.setdefault(alias, [by_code[code]])
    departments['bogota'] = '11'
    return by_code, by_name, departments


class BiDashboardMap(models.Model):
    _inherit = 'bi.dashboard.widget'

    @api.constrains('widget_type', 'dimension_field_id', 'series_field_id', 'map_city_field_id', 'map_level', 'data_source_id')
    def _check_world_map(self):
        for widget in self.filtered(lambda item: item.widget_type == 'world_map'):
            field = widget.dimension_field_id
            if not field or field.field_type not in {'many2one', 'char', 'text'}:
                raise ValidationError(_('El mapa requiere un campo País o un texto con código ISO de dos letras o nombre de país.'))
            if field.field_type == 'many2one' and field.field_id.sudo().relation != 'res.country':
                raise ValidationError(_('Seleccione una relación con País; por ejemplo Cliente › País.'))
            if field.calculation_kind == 'measure':
                raise ValidationError(_('La ubicación debe ser un campo o columna por registro.'))
            if widget.series_field_id:
                raise ValidationError(_('El mapa utiliza una ubicación y una medida; quite la serie.'))
            city = widget.map_city_field_id
            if city and (city.source_id != widget.data_source_id or city.calculation_kind == 'measure'
                         or city.field_type not in {'many2one', 'char', 'text'}
                         or (city.field_type == 'many2one' and city.field_id.sudo().relation != 'res.city')):
                raise ValidationError(_('Seleccione una ciudad o texto de ciudad de la misma fuente.'))

    def _map_city_field(self):
        if self.map_city_field_id:
            return self.map_city_field_id
        prefix = self.dimension_field_id.path.rsplit('.', 1)[0] + '.' if '.' in self.dimension_field_id.path else ''
        Model = self.env[self.data_source_id.model_name]
        if not prefix and Model._name != 'res.partner' and 'partner_id' in Model._fields:
            prefix = 'partner_id.'
        for path in [prefix + 'city_id', prefix + 'city']:
            city = self.data_source_id.field_ids.filtered(lambda field: field.path == path and field.calculation_kind != 'measure')[:1]
            if city:
                return city
        return self.env['bi.data.source.field']

    def _world_map_payload(self, Model, domain, level=None):
        """Aggregate all countries without applying the chart's top-N limit."""
        self.ensure_one()
        self._check_world_map()
        if (level or self.map_level) == 'cities':
            return self._city_map_payload(Model, domain)
        dimension, measure = self.dimension_field_id, self.measure_field_id
        aggregate = '__count' if self.aggregation == 'count' else f'{measure.path}:{self.aggregation}'
        fast = (dimension.calculation_kind == 'field' and '.' not in dimension.path
                and dimension.field_type == 'many2one' and Model._fields[dimension.path].store
                and (self.aggregation == 'count' or (
                    measure.calculation_kind == 'field' and '.' not in measure.path
                    and Model._fields[measure.path].store)))
        rows = []
        if fast:
            for country, value in Model._read_group(domain, groupby=[dimension.path], aggregates=[aggregate]):
                rows.append({
                    'code': country.code.upper() if country else False,
                    'label': country.display_name if country else _('Sin país'),
                    'value': value or 0,
                    'domain': [(dimension.path, '=', country.id if country else False)],
                })
            total = Model._read_group(domain, aggregates=[aggregate])[0][0] or 0
        else:
            records = Model.search(domain, limit=100001)
            if len(records) > 100000:
                raise ValidationError(_('Aplique filtros para calcular el mapa con hasta 100.000 registros relacionados o calculados.'))
            engine = self._formula_engine(records)
            aliases = {}
            if dimension.field_type != 'many2one':
                countries = self.env['res.country'].search([])
                aliases = {normalized_country(country.code): country for country in countries}
                languages = self.env['res.lang'].search([
                    ('code', 'in', list({self.env.lang, 'en_US', 'es_CO'} - {None, False})),
                ]).mapped('code')
                for language in languages:
                    for country in countries.with_context(lang=language):
                        aliases[normalized_country(country.name)] = country.with_env(self.env)
            groups = {}
            for record in records:
                raw = self._get_path_value(record, dimension, engine)
                country = raw if isinstance(raw, models.BaseModel) else aliases.get(normalized_country(raw))
                code = country.code.upper() if country else False
                label = country.display_name if country else str(raw) if raw else _('Sin país')
                key = code or ('unlocated', label)
                bucket = groups.setdefault(key, {'code': code, 'label': label, 'ids': []})
                bucket['ids'].append(record.id)
            for group in groups.values():
                rows.append({
                    'code': group['code'], 'label': group['label'],
                    'value': self._aggregate_field(Model.browse(group['ids']), measure, self.aggregation, records, engine),
                    'domain': [('id', 'in', group['ids'])],
                })
            total = self._aggregate_field(records, measure, self.aggregation, records, engine)
        rows.sort(key=lambda row: (row['value'] is not None, row['value'] or 0), reverse=True)
        return {'rows': rows, 'value': total, 'map_level': 'countries',
                'map_can_show_cities': bool(self._map_city_field())}

    def _city_map_payload(self, Model, domain):
        city_field = self._map_city_field()
        if not city_field:
            raise ValidationError(_('Prepare el campo Ciudad o Cliente › Ciudad en la fuente y selecciónelo en el mapa.'))
        dimension = self.dimension_field_id
        co = self.env.ref('base.co')
        if dimension.calculation_kind == 'field' and dimension.field_type == 'many2one':
            scope = [(dimension.path, '=', co.id)]
            records = Model.search(Domain.AND([domain, scope]), limit=100001)
        else:
            records = Model.search(domain, limit=100001)
            engine = self._formula_engine(records)
            if len(records) > 100000:
                raise ValidationError(_('Aplique filtros para ubicar hasta 100.000 registros por ciudad.'))
            records = records.filtered(lambda record: normalized_country(self._get_path_value(record, dimension, engine)) in {'co', 'colombia'})
            scope = [('id', 'in', records.ids)]
        if len(records) > 100000:
            raise ValidationError(_('Aplique filtros para ubicar hasta 100.000 registros por ciudad.'))
        engine = self._formula_engine(records)
        by_code, by_name, departments = municipality_catalog()
        groups = {}
        for record in records:
            raw = self._get_path_value(record, city_field, engine)
            state = self.env['res.country.state']
            code = ''
            text = ''
            if isinstance(raw, models.BaseModel):
                text = raw.name if raw else ''
                state = raw.state_id if raw and 'state_id' in raw._fields else state
                code = raw.dian_code if raw and 'dian_code' in raw._fields else ''
            else:
                text = str(raw or '').strip()
                prefix = city_field.path.rsplit('.', 1)[0] + '.' if '.' in city_field.path else ''
                state_field = self.data_source_id.field_ids.filtered(lambda field: field.path == prefix + 'state_id' and field.calculation_kind == 'field')[:1]
                if state_field:
                    state = self._get_path_value(record, state_field)
                if re.fullmatch(r'\d{5}', text):
                    code = text
            city = by_code.get(code)
            if not city and normalized_city(text) not in {'', '0', 'na', 'noaplica', 'sinciudad'}:
                candidates = by_name.get(normalized_city(text), [])
                department = ''
                if state:
                    department = state.dian_code if 'dian_code' in state._fields else ''
                    department = department or departments.get(normalized_city(state.name), '')
                    if not department and str(state.code).isdigit():
                        department = str(state.code).zfill(2)
                if department:
                    candidates = [candidate for candidate in candidates if candidate['department_code'] == department]
                city = candidates[0] if len(candidates) == 1 else None
            missing = normalized_city(text) in {'', '0', 'na', 'noaplica', 'sinciudad'}
            label = f"{city['name'].title()} · {city['department'].title()}" if city else _('Sin ciudad registrada') if missing else _('%s (sin ubicación inequívoca)', text)
            key = city['code'] if city else 'missing' if missing else ('unlocated', label, state.id if state else 0)
            bucket = groups.setdefault(key, {'city': city, 'label': label, 'ids': []})
            bucket['ids'].append(record.id)
        rows = []
        for bucket in groups.values():
            city = bucket['city']
            rows.append({
                'code': city['code'] if city else False, 'label': bucket['label'],
                'city_name': city['name'].title() if city else bucket['label'],
                'latitude': city['latitude'] if city else None, 'longitude': city['longitude'] if city else None,
                'value': self._aggregate_field(Model.browse(bucket['ids']), self.measure_field_id, self.aggregation, records, engine),
                'domain': [('id', 'in', bucket['ids'])],
            })
        rows.sort(key=lambda row: row['value'] or 0, reverse=True)
        return {'rows': rows, 'value': self._aggregate_field(records, self.measure_field_id, self.aggregation, records, engine),
                'map_level': 'cities', 'map_scope_domain': scope, 'map_can_show_cities': True,
                'map_view_box': [233, 198, 100, 60], 'map_country_code': 'CO'}
