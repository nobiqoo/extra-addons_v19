"""Live company payroll visuals backed by Odoo records and editable targets."""
from contextvars import ContextVar
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.tools import format_date


PAYROLL_METRICS = {
    'opening': 'Dotación inicial', 'closing': 'Dotación final', 'headcount': 'Dotación promedio',
    'exits': 'Retiros', 'turnover': 'Rotación', 'voluntary': 'Rotación voluntaria',
    'involuntary': 'Rotación involuntaria', 'turnover_trend': 'Rotación mensual y meta',
    'absence_days': 'Días de ausencia', 'scheduled_days': 'Días programados', 'absence_rate': 'Ausentismo',
    'overtime': 'Horas extra pagadas', 'ordinary_hours': 'Horas ordinarias programadas',
    'overtime_rate': 'Tasa de horas extra', 'absence_department': 'Ausentismo por departamento',
    'overtime_department': 'Horas extra por departamento', 'cost': 'Costo registrado en nómina',
    'cost_per_employee': 'Costo por empleado', 'burden': 'Factor sobre salario básico',
    'cost_department': 'Costo por departamento', 'cost_share': 'Participación por departamento',
    'cost_composition': 'Costo por concepto', 'cost_detail': 'Detalle de costos por departamento',
    'budget': 'Presupuesto de nómina', 'budget_variance': 'Variación frente al presupuesto',
    'cost_vs_budget': 'Costo frente al presupuesto', 'variance_department': 'Variación por departamento',
    'early_turnover': 'Rotación temprana', 'tenure': 'Antigüedad promedio',
    'cover_days': 'Tiempo de cubrimiento de vacantes', 'novelties': 'Novedades de nómina',
    'novelties_trend': 'Novedades por mes', 'payroll_income_ratio': 'Nómina sobre ingresos operacionales',
}
_DEPARTMENT_MEASURES = {
    'absence_department': 'absence_rate', 'overtime_department': 'overtime',
    'cost_department': 'cost', 'cost_share': 'cost_share', 'variance_department': 'budget_variance',
}
_TREND = {'turnover_trend', 'novelties_trend', 'cost_vs_budget'}
_TARGET_METRICS = {'turnover_trend', 'budget', 'budget_variance', 'variance_department'}
_PAY_AMOUNTS = {
    'overtime', 'overtime_rate', 'overtime_department', 'cost', 'cost_per_employee', 'burden',
    'cost_department', 'cost_share', 'cost_composition', 'cost_detail', 'budget', 'budget_variance',
    'cost_vs_budget', 'variance_department', 'novelties', 'novelties_trend', 'payroll_income_ratio',
}
_STAFF_WITH_AMOUNTS = {'overtime_rate', 'overtime_department', 'cost_per_employee', 'cost_detail'}
_PAYROLL_REQUEST = ContextVar('odone_bi_payroll_request', default=None)


def nullable_sum(values):
    available = [value for value in values if value is not None]
    return sum(available) if available else None


def ratio(numerator, denominator):
    return numerator / denominator if numerator is not None and denominator and denominator > 0 else None


def month_end(day):
    return day.replace(day=1) + relativedelta(months=1) - timedelta(days=1)


def month_windows(start, end):
    current = start
    while current <= end:
        last = min(end, month_end(current))
        yield current, last
        current = last + timedelta(days=1)


def indicator_values(facts, budget=None, total_cost=None):
    opening, closing = facts.get('opening'), facts.get('closing')
    headcount = (opening + closing) / 2 if None not in (opening, closing) else None
    cost, basic = facts.get('cost'), facts.get('salary')
    burden = ratio(cost, basic)
    overtime = facts.get('overtime_hours')
    return {
        'opening': opening, 'closing': closing, 'headcount': headcount,
        'exits': facts.get('exits'), 'turnover': ratio(facts.get('exits'), headcount),
        'voluntary': ratio(facts.get('voluntary'), headcount),
        'involuntary': ratio(facts.get('involuntary'), headcount),
        'absence_days': facts.get('absence_days'), 'scheduled_days': facts.get('scheduled_days'),
        'absence_rate': ratio(facts.get('absence_days'), facts.get('scheduled_days')),
        'overtime': overtime, 'ordinary_hours': facts.get('ordinary_hours'),
        'overtime_rate': ratio(overtime, facts.get('ordinary_hours')),
        'cost': cost, 'cost_per_employee': ratio(cost, headcount),
        'burden': burden - 1 if burden is not None else None, 'cost_share': ratio(cost, total_cost),
        'budget': budget, 'budget_variance': ratio(cost - budget, budget) if None not in (cost, budget) else None,
        'early_turnover': ratio(facts.get('early_exits'), facts.get('hires')),
        'tenure': ratio(facts.get('tenure_days'), closing),
        'cover_days': ratio(facts.get('cover_days'), facts.get('filled_vacancies')),
        'novelties': facts.get('novelties'),
    }


class BiPayrollDashboard(models.Model):
    _inherit = 'bi.dashboard'

    @api.model
    def get_dashboard_data(self, dashboard_id, filters=None):
        token = _PAYROLL_REQUEST.set({})
        try:
            return super().get_dashboard_data(dashboard_id, filters)
        finally:
            _PAYROLL_REQUEST.reset(token)


class BiPayrollWidget(models.Model):
    _inherit = 'bi.dashboard.widget'

    payroll_metric = fields.Selection(list(PAYROLL_METRICS.items()), string='Indicador de nómina')

    @api.constrains('payroll_metric', 'widget_type', 'data_source_id', 'dashboard_id', 'finance_metric', 'comparison_spec')
    def _check_payroll_configuration(self):
        for widget in self.filtered('payroll_metric'):
            if (widget.data_source_id.model_name != 'hr.employee' or not widget.dashboard_id.company_id
                    or widget.finance_metric or widget.comparison_spec):
                raise ValidationError(_('El indicador de nómina necesita una fuente de empleados y una compañía.'))
            metric = widget.payroll_metric
            if metric == 'cost_detail':
                allowed = {'table'}
            elif metric in _TREND - {'cost_vs_budget'}:
                allowed = {'line', 'bar', 'area'}
            elif metric in {'cost_vs_budget', 'cost_composition'}:
                allowed = {'bar', 'horizontal_bar'}
            elif metric in _DEPARTMENT_MEASURES:
                allowed = {'bar', 'horizontal_bar', 'pie', 'doughnut'}
            else:
                allowed = {'kpi'}
            if widget.widget_type not in allowed:
                raise ValidationError(_('Seleccione un tipo de visual compatible con este indicador de nómina.'))

    def _payroll_cached(self, key, compute):
        cache = _PAYROLL_REQUEST.get()
        if cache is None:
            return compute()
        key = (self.env.uid, self.env.su, self.dashboard_id.company_id.id, *key)
        if key not in cache:
            cache[key] = compute()
        return cache[key]

    def _payroll_dates(self, filters, company):
        start = fields.Date.to_date(filters.get('date_from'))
        end = fields.Date.to_date(filters.get('date_to'))
        if not end:
            today = fields.Date.context_today(self)
            latest = self._payroll_cached(('latest',), lambda: self.env['bi.payroll.amounts']._default_end(company))
            end = today if start else month_end(min(latest or today, today))
            if start and start > end:
                end = month_end(start)
        if not start:
            start = end.replace(month=1, day=1) if self.payroll_metric in _TREND else end.replace(day=1)
        if start > end:
            raise ValidationError(_('La fecha Desde debe ser anterior o igual a Hasta.'))
        return start, end

    def _payroll_facts(self, company, start, end, needs_staff, needs_amounts):
        combined, notes = {}, []
        for required, kind in ((needs_staff, 'staff'), (needs_amounts, 'amounts')):
            if not required:
                continue
            result = self._payroll_cached(
                (kind, start, end),
                lambda: self.env[f'bi.payroll.{kind}']._facts(company, start, end),
            )
            for department, values in result['departments'].items():
                combined.setdefault(department, {}).update(values)
            if result['note']:
                notes.append(result['note'])
        return combined, notes

    def _payroll_targets(self, start, end, key):
        """Only complete monthly entries are comparable to a full reporting period."""
        if start.day != 1 or end != month_end(end):
            return {}
        table = self.dashboard_id.reference_table_ids.filtered(lambda item: item.code == 'metas_nomina')
        if not table:
            return {}
        months = {first.isoformat() for first, _last in month_windows(start, end)}
        targets, repeated = {}, set()
        for row in table.row_ids:
            values = row._raw_values()
            month, amount = values.get('mes'), values.get(key)
            if month not in months or type(amount) not in (int, float) or amount < 0:
                continue
            department = (values.get('departamento') or '').strip().casefold()
            monthly = targets.setdefault(department, {})
            if month in monthly:
                repeated.add(department)
            monthly[month] = amount
        return {department: sum(entries.values()) for department, entries in targets.items()
                if department not in repeated and entries.keys() == months}

    def _payroll_operating_income(self, company, start, end):
        model = self.env['account.move.line'].with_company(company)
        if not model.has_access('read'):
            return None
        total = model._read_group([
            ('company_id', '=', company.id), ('parent_state', '=', 'posted'),
            ('account_id.account_type', '=', 'income'), ('date', '>=', start), ('date', '<=', end),
        ], [], ['balance:sum'])
        return -total[0][0] if total and total[0][0] is not None else None

    @staticmethod
    def _payroll_budget(targets, departments):
        if '' in targets:
            return targets['']
        paid = {row['label'].casefold() for row in departments if row.get('cost') is not None}
        if paid <= targets.keys():
            return nullable_sum(targets.values())
        return None

    def _payroll_trend(self, company, start, end, metric):
        rows, goals, notes = [], [], []
        rotation = metric == 'turnover_trend'
        key = {'turnover_trend': 'turnover', 'cost_vs_budget': 'cost', 'novelties_trend': 'novelties'}[metric]
        for first, last in month_windows(start, end):
            data, period_notes = self._payroll_facts(company, first, last, rotation, not rotation)
            notes.extend(period_notes)
            facts = self._payroll_totals(data)
            values = indicator_values(facts)
            value = values[key]
            rows.append({'label': format_date(self.env, first, date_format='MMM yy'), 'value': value})
            if rotation:
                goal = self._payroll_targets(first, last, 'meta_rotacion_pct').get('')
                goals.append(goal / 100 if goal is not None else None)
            elif metric == 'cost_vs_budget':
                targets = self._payroll_targets(first, last, 'presupuesto')
                goals.append(self._payroll_budget(targets, data.values()))
        datasets = []
        if rotation:
            datasets.append({'label': _('Rotación real'), 'values': [row['value'] for row in rows]})
            if any(goal is not None for goal in goals):
                datasets.append({'label': _('Meta de rotación'), 'values': goals})
            else:
                notes.append(_('Puedes registrar la meta mensual en Datos manuales.'))
        elif metric == 'cost_vs_budget':
            datasets.extend([
                {'label': _('Costo registrado'), 'values': [row['value'] for row in rows]},
                {'label': _('Presupuesto'), 'values': goals},
            ])
            if all(goal is None for goal in goals):
                notes.append(_('Puedes registrar el presupuesto mensual en Datos manuales.'))
        result = {'rows': rows}
        if datasets:
            result['datasets'] = datasets
        return result, notes

    @staticmethod
    def _payroll_totals(data):
        values = {}
        for row in data.values():
            for key, value in row.items():
                if key not in {'label', 'concepts'}:
                    values.setdefault(key, []).append(value)
        return {key: None if None in amounts else sum(amounts) for key, amounts in values.items()}

    def _payroll_cost_table(self, departments, currency):
        columns = [
            {'key': 'c0', 'label': _('Departamento'), 'numeric': False},
            {'key': 'c1', 'label': _('Dotación promedio'), 'numeric': True},
            {'key': 'c2', 'label': _('Costo registrado'), 'numeric': True, 'currency': currency},
            {'key': 'c3', 'label': _('Costo por empleado'), 'numeric': True, 'currency': currency},
        ]
        return {'columns': columns, 'rows': [
            {'label': row['label'], 'value': values['cost'],
             'cells': [row['label'], values['headcount'], values['cost'], values['cost_per_employee']]}
            for row, values in departments
        ]}

    def _payroll_period_payload(self, company, start, end, metric):
        needs_amounts = metric in _PAY_AMOUNTS
        data, notes = self._payroll_facts(company, start, end, not needs_amounts or metric in _STAFF_WITH_AMOUNTS, needs_amounts)
        facts = self._payroll_totals(data)
        targets = self._payroll_targets(start, end, 'presupuesto') if metric in _TARGET_METRICS else {}
        departments = sorted(data.values(), key=lambda row: row['label'].casefold())
        budget = self._payroll_budget(targets, departments)
        totals = indicator_values(facts, budget)
        result = {'rows': [], 'value': totals.get(metric)}
        dimensions = [
            (row, indicator_values(row, targets.get(row['label'].casefold()), facts.get('cost')))
            for row in departments
        ]
        if metric in _DEPARTMENT_MEASURES:
            key = _DEPARTMENT_MEASURES[metric]
            result['rows'] = [{'label': row['label'], 'value': values[key]} for row, values in dimensions
                              if values[key] is not None]
        elif metric == 'cost_composition':
            names = sorted({name for row in departments for name in row.get('concepts', {})})
            result['rows'] = [{'label': name,
                               'value': nullable_sum(row.get('concepts', {}).get(name) for row in departments)}
                              for name in names]
        elif metric == 'cost_detail':
            result.update(self._payroll_cost_table(dimensions, company.currency_id.name))
        elif metric == 'payroll_income_ratio':
            result['value'] = ratio(facts.get('cost'), self._payroll_operating_income(company, start, end))
        if metric in _TARGET_METRICS and budget is None:
            notes.append(_('El presupuesto requiere meses completos y metas registradas para la compañía o sus departamentos.'))
        return result, notes

    def _payroll_payload(self, filters):
        self._check_payroll_configuration()
        company = self.dashboard_id.company_id
        if company not in self.env.companies:
            raise AccessError(_('Selecciona la compañía de este tablero de nómina.'))
        start, end = self._payroll_dates(filters, company)
        metric = self.payroll_metric
        if self.dashboard_id.scope_enabled and not self.dashboard_id._is_scope_editor():
            result = {'rows': [], 'columns': []} if metric == 'cost_detail' else {'rows': []}
            notes = [_('La visual necesita acceso a los indicadores de nómina de la compañía.')]
        elif metric in _TREND:
            result, notes = self._payroll_trend(company, start, end, metric)
        else:
            result, notes = self._payroll_period_payload(company, start, end, metric)
        result.setdefault('value', None)
        has_data = (result['value'] is not None or any(row['value'] is not None for row in result['rows'])
                    or any(value is not None for dataset in result.get('datasets', []) for value in dataset['values']))
        if not has_data:
            notes.append(_('No hay datos suficientes para este indicador en el período seleccionado.'))
        return {**result, 'payroll_metric': metric,
                'payroll_has_data': has_data,
                'payroll_period': f'{format_date(self.env, start)} – {format_date(self.env, end)}',
                'payroll_note': ' '.join(dict.fromkeys(notes))}

    @api.model
    def get_detail_action(self, widget_id, row_domain=None, filters=None):
        widget = self.browse(int(widget_id)).exists()
        if widget and widget.payroll_metric:
            widget.check_access('read')
            raise ValidationError(_('Consulta los registros de origen en Empleados y Nómina.'))
        return super().get_detail_action(widget_id, row_domain, filters)
