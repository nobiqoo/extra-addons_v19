# -*- coding: utf-8 -*-
"""Tableros de indicadores configurables.

Cada gráfico es un registro: modelo, medida, agregación, agrupación (y serie),
filtro, periodo, meta, tipo y tamaño. Los datos se calculan con _read_group como
el usuario que mira el tablero, así que respetan sus permisos y reglas de
registro. Solo se pueden graficar los modelos de la lista blanca
(_allowed_models); los módulos que heredan la amplían.
"""
from datetime import date, datetime, time

from babel.dates import format_date
from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import safe_eval

INTERVALS = [('day', 'Día'), ('week', 'Semana'), ('month', 'Mes'), ('quarter', 'Trimestre'), ('year', 'Año')]
INTERVAL_DELTA = {'day': relativedelta(days=1), 'week': relativedelta(weeks=1), 'month': relativedelta(months=1),
                  'quarter': relativedelta(months=3), 'year': relativedelta(years=1)}
NUMERIC = ('integer', 'float', 'monetary')
GROUPABLE = ('many2one', 'selection', 'date', 'datetime', 'boolean', 'char')


class SafetyDashboardBoard(models.Model):
    _name = 'safety.dashboard.board'
    _description = 'Tablero de indicadores'
    _order = 'sequence, id'

    name = fields.Char('Nombre', required=True)
    sequence = fields.Integer('Secuencia', default=10)
    active = fields.Boolean('Activo', default=True)
    description = fields.Char('Descripción')
    company_id = fields.Many2one('res.company', 'Compañía', help='Vacío = visible en todas las compañías.')
    chart_ids = fields.One2many('safety.dashboard.chart', 'board_id', 'Gráficos')
    chart_count = fields.Integer('N.º de gráficos', compute='_compute_chart_count')

    def _compute_chart_count(self):
        for rec in self:
            rec.chart_count = len(rec.chart_ids)

    @api.model
    def get_boards(self):
        return [{'id': b.id, 'name': b.name, 'description': b.description or ''} for b in self.search([])]

    def get_board_data(self):
        self.ensure_one()
        return [chart.get_chart_data() for chart in self.chart_ids.sorted(lambda c: (c.sequence, c.id))]


class SafetyDashboardChart(models.Model):
    _name = 'safety.dashboard.chart'
    _description = 'Gráfico de indicadores'
    _order = 'sequence, id'

    name = fields.Char('Título', required=True)
    board_id = fields.Many2one('safety.dashboard.board', 'Tablero', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer('Secuencia', default=10)
    active = fields.Boolean('Activo', default=True)
    chart_type = fields.Selection([
        ('bar', 'Barras'), ('line', 'Líneas'), ('pie', 'Torta'), ('doughnut', 'Dona'), ('kpi', 'Número (KPI)'),
    ], string='Tipo', required=True, default='bar')
    size = fields.Selection([('sm', 'Pequeño (1/3)'), ('md', 'Mediano (1/2)'), ('lg', 'Ancho completo')],
                            string='Tamaño', required=True, default='md')
    model_name = fields.Selection(selection='_selection_models', string='Datos de', required=True)
    aggregator = fields.Selection([
        ('count', 'Cantidad de registros'), ('sum', 'Suma'), ('avg', 'Promedio'), ('max', 'Máximo'), ('min', 'Mínimo'),
    ], string='Cálculo', required=True, default='count')
    measure_field_id = fields.Many2one('ir.model.fields', 'Medida', ondelete='cascade',
                                       domain="[('model', '=', model_name), ('store', '=', True), "
                                              "('ttype', 'in', ('integer', 'float', 'monetary'))]")
    groupby_field_id = fields.Many2one('ir.model.fields', 'Agrupar por', ondelete='cascade',
                                       domain="[('model', '=', model_name), ('store', '=', True), "
                                              "('ttype', 'in', ('many2one', 'selection', 'date', 'datetime', 'boolean', 'char'))]")
    interval = fields.Selection(INTERVALS, 'Intervalo', default='month')
    series_field_id = fields.Many2one('ir.model.fields', 'Series por', ondelete='cascade',
                                      domain="[('model', '=', model_name), ('store', '=', True), "
                                             "('ttype', 'in', ('many2one', 'selection', 'boolean'))]",
                                      help='Segunda agrupación: una barra o línea por cada valor.')
    stacked = fields.Boolean('Apilado')
    date_field_id = fields.Many2one('ir.model.fields', 'Campo de fecha del periodo', ondelete='cascade',
                                    domain="[('model', '=', model_name), ('store', '=', True), "
                                           "('ttype', 'in', ('date', 'datetime'))]")
    months_back = fields.Integer('Últimos meses', default=12, help='0 = sin límite de fecha.')
    domain = fields.Char('Filtro', default='[]')
    target_value = fields.Float('Meta')
    target_label = fields.Char('Etiqueta de la meta', default=lambda self: _('Meta'))
    target_mode = fields.Selection([('max', 'Debe quedar por debajo'), ('min', 'Debe quedar por encima')],
                                   string='La meta es', default='max')
    decimals = fields.Integer('Decimales', default=2)
    unit = fields.Char('Unidad', help='Ej.: %, días, COP')

    @api.model
    def _allowed_models(self):
        """Modelos que se pueden graficar. No incluye datos médicos ni de convivencia."""
        return [
            ('safety.incident', _('Eventos')),
            ('safety.action', _('Acciones')),
            ('safety.inspection', _('Inspecciones')),
            ('safety.ppe.assignment', _('Entregas de EPP')),
            ('safety.training', _('Capacitaciones')),
            ('safety.training.attendance', _('Asistencia a capacitaciones')),
            ('risk.assessment', _('Evaluaciones de riesgo')),
            ('permit.to.work', _('Permisos de trabajo')),
            ('emergency.dispatch', _('Emergencias y simulacros')),
            ('safety.compliance', _('Cumplimiento legal')),
        ]

    @api.model
    def _selection_models(self):
        return self._allowed_models()

    @api.onchange('model_name')
    def _onchange_model_name(self):
        self.measure_field_id = self.groupby_field_id = self.series_field_id = self.date_field_id = False
        self.domain = '[]'

    @api.constrains('aggregator', 'measure_field_id', 'chart_type', 'groupby_field_id', 'model_name',
                    'series_field_id', 'date_field_id')
    def _check_config(self):
        allowed = dict(self._allowed_models())
        for rec in self:
            if rec.model_name not in allowed:
                raise ValidationError(_('No se puede graficar ese modelo.'))
            for f in (rec.measure_field_id, rec.groupby_field_id, rec.series_field_id, rec.date_field_id):
                if f and f.model != rec.model_name:
                    raise ValidationError(_('El campo %s no pertenece al modelo elegido.', f.field_description))
            if rec.aggregator != 'count' and not rec.measure_field_id:
                raise ValidationError(_('Elija la medida para calcular %s.', rec.aggregator))
            if rec.chart_type != 'kpi' and not rec.groupby_field_id:
                raise ValidationError(_('Elija "Agrupar por" en el gráfico %s.', rec.name))
            if rec.chart_type in ('pie', 'doughnut') and rec.series_field_id:
                raise ValidationError(_('Los gráficos de torta y dona no admiten series.'))

    # ---------------------------------------------------------------- datos
    def _base_domain(self):
        self.ensure_one()
        ctx = {'uid': self.env.uid, 'user': self.env.user, 'company_ids': self.env.companies.ids,
               'context_today': lambda: fields.Date.context_today(self), 'relativedelta': relativedelta,
               'datetime': datetime, 'date': date}
        try:
            domain = list(safe_eval(self.domain or '[]', ctx))
        except Exception as e:
            raise UserError(_('El filtro del gráfico "%s" no es válido: %s', self.name, e))
        if self.months_back and self.date_field_id:
            start = fields.Date.context_today(self).replace(day=1) - relativedelta(months=self.months_back - 1)
            value = start if self.date_field_id.ttype == 'date' else datetime.combine(start, time.min)
            domain.append((self.date_field_id.name, '>=', value))
        return domain

    def _group_spec(self, field):
        if field.ttype in ('date', 'datetime'):
            return '%s:%s' % (field.name, self.interval or 'month')
        return field.name

    def _label(self, field, value):
        if field.ttype in ('date', 'datetime'):
            if not value:
                return _('Sin fecha')
            day = value.date() if isinstance(value, datetime) else value
            lang = (self.env.lang or 'es_CO').replace('-', '_')
            pattern = {'day': 'd MMM yyyy', 'week': "'Sem.' w yyyy", 'month': 'MMM yyyy',
                       'quarter': 'QQQ yyyy', 'year': 'yyyy'}[self.interval or 'month']
            try:
                return format_date(day, pattern, locale=lang)
            except Exception:
                return str(day)
        if field.ttype == 'many2one':
            return value.display_name if value else _('Sin definir')
        if field.ttype == 'selection':
            labels = dict(self.env[self.model_name]._fields[field.name]._description_selection(self.env))
            return labels.get(value, _('Sin definir')) if value else _('Sin definir')
        if field.ttype == 'boolean':
            return _('Sí') if value else _('No')
        return value or _('Sin definir')

    def _value_domain(self, field, value):
        name = field.name
        if field.ttype in ('date', 'datetime'):
            if not value:
                return [(name, '=', False)]
            end = value + INTERVAL_DELTA[self.interval or 'month']
            return [(name, '>=', value), (name, '<', end)]
        if field.ttype == 'many2one':
            return [(name, '=', value.id if value else False)]
        return [(name, '=', value)]

    def _prefetch_field_metadata(self):
        """Lee como superusuario la definición de los campos del gráfico (ir.model.fields), que los
        usuarios de SST o calidad no pueden leer; los datos se siguen calculando con sus permisos."""
        charts = self.sudo()
        fields_meta = (charts.measure_field_id | charts.groupby_field_id | charts.series_field_id
                       | charts.date_field_id)
        fields_meta.fetch(['name', 'ttype', 'model'])

    def get_chart_data(self):
        self.ensure_one()
        self._prefetch_field_metadata()
        Model = self.env[self.model_name]
        domain = self._base_domain()
        agg = '__count' if self.aggregator == 'count' else '%s:%s' % (self.measure_field_id.name, self.aggregator)
        result = {
            'id': self.id, 'name': self.name, 'type': self.chart_type, 'size': self.size, 'stacked': self.stacked,
            'model': self.model_name, 'unit': self.unit or '', 'decimals': self.decimals,
            'target': self.target_value or False, 'target_label': self.target_label or _('Meta'),
            'target_mode': self.target_mode, 'domain': domain,
        }
        try:
            if self.chart_type == 'kpi' or not self.groupby_field_id:
                [(value,)] = Model._read_group(domain, [], [agg])
                result.update(value=round(value or 0, self.decimals))
                return result
            gb = self.groupby_field_id
            groupby = [self._group_spec(gb)]
            if self.series_field_id:
                groupby.append(self._group_spec(self.series_field_id))
            rows = Model._read_group(domain, groupby, [agg])
        except Exception as e:  # p. ej. sin acceso al modelo
            result.update(error=str(e))
            return result
        keys, series = [], []
        values = {}
        for row in rows:
            gval, sval, measure = (row[0], row[1], row[2]) if self.series_field_id else (row[0], None, row[1])
            if gval not in keys:
                keys.append(gval)
            if sval not in series:
                series.append(sval)
            values[(gval, sval)] = round(measure or 0, self.decimals)
        result['labels'] = [self._label(gb, k) for k in keys]
        result['datasets'] = []
        for s in series:
            result['datasets'].append({
                'label': self._label(self.series_field_id, s) if self.series_field_id else self.name,
                'data': [values.get((k, s), 0) for k in keys],
                'domains': [self._value_domain(gb, k) + (self._value_domain(self.series_field_id, s)
                                                         if self.series_field_id else []) for k in keys],
            })
        return result

    def action_move(self, direction):
        """Mueve el gráfico una posición antes (-1) o después (1) dentro de su tablero."""
        self.ensure_one()
        charts = self.board_id.chart_ids.sorted(lambda c: (c.sequence, c.id))
        ids = charts.ids
        i = ids.index(self.id)
        j = max(0, min(len(ids) - 1, i + direction))
        ids[i], ids[j] = ids[j], ids[i]
        for seq, chart in enumerate(self.browse(ids), start=1):
            chart.sequence = seq * 10
        return True
