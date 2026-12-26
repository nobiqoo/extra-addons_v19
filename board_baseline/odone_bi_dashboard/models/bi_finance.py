"""Read-only accounting visuals. Historical balances never use today's residual."""
import calendar
from bisect import bisect_left
from collections import defaultdict
from contextvars import ContextVar
from datetime import date, timedelta

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError
from odoo.fields import Domain


METRICS = [
    ('credit_sales', 'Ventas netas a crédito'), ('ar_opening', 'Cartera inicial'),
    ('ar_closing', 'Cartera final'), ('ar_average', 'Cartera promedio'),
    ('ar_turnover', 'Rotación de cartera (veces)'), ('ar_days', 'Días de cartera'),
    ('ar_overdue', 'Cartera vencida al corte'), ('ar_aging', 'Antigüedad de cartera'),
    ('ar_detail', 'Facturas pendientes al corte'),
    ('ar_current', 'Cartera vigente al corte'), ('ar_cutoff', 'Fecha de corte de cartera'),
    ('ar_age_1_30', 'Mora de 1 a 30 días'), ('ar_age_31_60', 'Mora de 31 a 60 días'),
    ('ar_age_61_90', 'Mora de 61 a 90 días'), ('ar_age_91_plus', 'Mora de más de 90 días'),
    ('ar_aging_trend', 'Evolución de cartera vigente y vencida'),
]
PREFIXES = {'administration': ['51'], 'selling': ['52'], 'nonoperating': ['53'],
            'tax': ['54'], 'production': ['7'], 'gains': ['47', '57']}
INCOME_TYPES = ['income', 'income_other', 'expense', 'expense_depreciation', 'expense_direct_cost']
AGING_UPPER_BOUNDS = (0, 30, 60, 180, 360)
SNAPSHOT_BANDS = {
    'ar_current': (0, 0), 'ar_overdue': (1, None),
    'ar_age_1_30': (1, 30), 'ar_age_31_60': (31, 60),
    'ar_age_61_90': (61, 90), 'ar_age_91_plus': (91, None),
}
TREND_BANDS = {'current': (0, 0), 'early': (1, 12), 'ordinary': (13, None)}
SNAPSHOT_METRICS = {*SNAPSHOT_BANDS, 'ar_cutoff', 'ar_detail', 'ar_aging'}
_RECEIVABLE_REQUEST = ContextVar('bi_receivable_request', default=None)


def period(filters, today):
    start = fields.Date.to_date(filters.get('date_from')) or today.replace(month=1, day=1)
    end = fields.Date.to_date(filters.get('date_to')) or today
    if start > end:
        raise ValidationError(_('La fecha inicial debe ser anterior o igual a la final.'))
    return start, end


def _in_age_range(days, bounds):
    low, high = bounds
    return days >= low and (high is None or days <= high)


class BiFinanceDashboard(models.Model):
    _inherit = 'bi.dashboard'

    @api.model
    def get_dashboard_data(self, dashboard_id, filters=None):
        token = _RECEIVABLE_REQUEST.set({})
        try:
            return super().get_dashboard_data(dashboard_id, filters)
        finally:
            _RECEIVABLE_REQUEST.reset(token)


class BiFinanceWidget(models.Model):
    _inherit = 'bi.dashboard.widget'

    finance_metric = fields.Selection(METRICS, string='Indicador de cartera')
    finance_cutoff_date = fields.Date(
        string='Fecha de corte fija',
        help='Para antigüedad de cartera. Si se deja vacía, se usa la fecha Hasta del tablero o la fecha actual.',
    )
    finance_second_cutoff_date = fields.Date(string='Segundo corte de cartera')
    finance_compare = fields.Selection([
        ('none', 'Sin comparación'),
        ('previous_year', 'Mismo período del año anterior'),
        ('two_cutoffs', 'Dos cortes de cartera'),
    ], string='Comparación financiera', default='previous_year', required=True)
    finance_account_prefixes = fields.Json(string='Prefijos de clasificación contable', default=lambda self: dict(PREFIXES))

    @api.constrains('finance_metric', 'widget_type', 'data_source_id', 'finance_account_prefixes',
                    'finance_compare', 'finance_cutoff_date', 'finance_second_cutoff_date')
    def _check_finance_configuration(self):
        for widget in self:
            if widget.finance_compare == 'two_cutoffs':
                if widget.finance_metric != 'ar_aging' or widget.widget_type not in {'bar', 'horizontal_bar'}:
                    raise ValidationError(_('Compare dos cortes con un gráfico de barras de antigüedad de cartera.'))
                if not widget.finance_cutoff_date or not widget.finance_second_cutoff_date:
                    raise ValidationError(_('Seleccione las dos fechas de corte de cartera.'))
                if widget.finance_cutoff_date >= widget.finance_second_cutoff_date:
                    raise ValidationError(_('La fecha del primer corte debe ser anterior a la del segundo.'))
            if not widget.finance_metric and widget.widget_type != 'financial_statement':
                continue
            if widget.data_source_id.model_name != 'account.move.line':
                raise ValidationError(_('Los indicadores financieros requieren una fuente de apuntes contables (account.move.line).'))
            if widget.widget_type == 'financial_statement' and widget.finance_metric:
                raise ValidationError(_('El estado de resultados no usa un indicador de cartera.'))
            allowed = ({'pie', 'kpi', 'horizontal_bar', 'bar', 'doughnut'} if widget.finance_metric == 'ar_aging' else
                       {'table'} if widget.finance_metric == 'ar_detail' else
                       {'line', 'bar', 'horizontal_bar', 'area'} if widget.finance_metric == 'ar_aging_trend' else
                       {'kpi'} if widget.finance_metric in SNAPSHOT_METRICS - {'ar_overdue'} else
                       {'kpi', 'line', 'bar', 'horizontal_bar', 'area'} if widget.finance_metric else {'financial_statement'})
            if widget.widget_type not in allowed:
                raise ValidationError(_('Seleccione un tipo de visual compatible con el indicador financiero.'))
            spec = widget.finance_account_prefixes
            if (not isinstance(spec, dict) or set(spec) != set(PREFIXES)
                    or any(not isinstance(values, list) or len(values) > 20
                           or any(not isinstance(value, str) or not value.isascii() or not value.isdigit()
                                  or not 1 <= len(value) <= 12 for value in values) for values in spec.values())):
                raise ValidationError(_('Revise los prefijos numéricos de las categorías del estado de resultados.'))

    def _finance_base(self, filters):
        self.ensure_one()
        self._check_finance_configuration()
        company = self.dashboard_id.company_id or self.env.company
        # Retain source domains, mandatory user scopes and visual/interactive filters.
        # Date bounds are applied explicitly for each opening, closing and period query.
        protected = {**filters, 'date_from': False, 'date_to': False}
        domain = self._query_domain(protected) & Domain('company_id', '=', company.id) & Domain('parent_state', '=', 'posted')
        return self.env['account.move.line'].with_company(company), domain, company

    def _finance_period(self, filters):
        today = fields.Date.context_today(self)
        if self.finance_metric in SNAPSHOT_METRICS | {'ar_aging_trend'}:
            cutoff = min(fields.Date.to_date(filters.get('date_to')) or today, today)
            if self.finance_metric == 'ar_aging_trend':
                return fields.Date.to_date(filters.get('date_from')) or cutoff.replace(month=1, day=1), cutoff
            if self.finance_metric == 'ar_aging':
                cutoff = (self.finance_second_cutoff_date if self.finance_compare == 'two_cutoffs'
                          else self.finance_cutoff_date or cutoff)
            return cutoff, cutoff
        return period(filters, today)

    def _finance_sum(self, Model, domain):
        return Model.env.company.currency_id.round(Model._read_group(domain, [], ['balance:sum'])[0][0] or 0.0)

    def _credit_sales(self, Model, domain, start, end):
        grouped = Model._read_group(domain & Domain('date', '>=', start) & Domain('date', '<=', end)
                                   & Domain('account_id.account_type', 'in', ['income', 'income_other'])
                                   & Domain('move_id.move_type', 'in', ['out_invoice', 'out_refund']),
                                   ['move_id'], ['balance:sum'])
        total = 0.0
        for move, balance in grouped:
            origin = move.reversed_entry_id if move.move_type == 'out_refund' and move.reversed_entry_id else move
            # Terms, not today's payment state, determine whether the sale was on credit.
            if origin.invoice_date and origin.invoice_date_due and origin.invoice_date_due > origin.invoice_date:
                total -= balance or 0.0
        return Model.env.company.currency_id.round(total)

    def _finance_numbers(self, Model, domain, start, end):
        receivable = domain & Domain('account_id.account_type', '=', 'asset_receivable')
        opening = self._finance_sum(Model, receivable & Domain('date', '<', start))
        closing = self._finance_sum(Model, receivable & Domain('date', '<=', end))
        average = (opening + closing) / 2
        sales = self._credit_sales(Model, domain, start, end)
        turnover = sales / average if average > 0 and sales > 0 and not Model.env.company.currency_id.is_zero(average) else None
        return {'credit_sales': sales, 'ar_opening': opening, 'ar_closing': closing, 'ar_average': average,
                'ar_turnover': turnover, 'ar_days': ((end - start).days + 1) / turnover if turnover else None}

    def _receivable_lines(self, Model, domain, end):
        return Model.search_fetch(
            domain & Domain('account_id.account_type', '=', 'asset_receivable') & Domain('date', '<=', end),
            ['balance', 'date', 'date_maturity'], order='id',
        )

    def _receivable_items(self, Model, domain, end):
        cache = _RECEIVABLE_REQUEST.get()
        key = (Model.env.uid, Model.env.su, tuple(Model.env.companies.ids), Model.env.company.id, repr(domain), end)
        if cache is not None and key in cache:
            return cache[key]
        lines = self._receivable_lines(Model, domain, end)
        if not lines:
            return []
        residuals = {line.id: line.balance for line in lines}
        # As in Odoo's aged partner balance, use the latest accounting date of
        # the two matched lines, even for items fully reconciled today.
        Partial = Model.env['account.partial.reconcile']
        for field, sign in (('debit_move_id', -1), ('credit_move_id', 1)):
            matched = Partial._read_group(
                Domain('max_date', '<=', end) & Domain(field, 'in', lines.ids),
                [field], ['amount:sum'],
            )
            for line, amount in matched:
                residuals[line.id] += sign * amount
        currency = Model.env.company.currency_id
        items = [(line, currency.round(residuals[line.id]), max(0, (end - (line.date_maturity or line.date)).days))
                 for line in lines if currency.compare_amounts(residuals[line.id], 0) > 0]
        if cache is not None:
            cache[key] = items
        return items

    def _aging_trend_cutoffs(self, start, end):
        cutoffs = []
        while start <= end:
            if len(cutoffs) == 60:
                raise ValidationError(_('Seleccione hasta cinco años para la evolución mensual de cartera.'))
            last = start.replace(day=calendar.monthrange(start.year, start.month)[1])
            cutoffs.append(min(last, end))
            start = last + timedelta(days=1)
        return cutoffs

    def _aging_trend_balances(self, Model, domain, cutoffs):
        size = len(cutoffs)
        changes = [[0.0] * (size + 1) for band in TREND_BANDS]
        if not cutoffs:
            return [[], [], []]
        lines = self._receivable_lines(Model, domain, cutoffs[-1])
        events = defaultdict(lambda: defaultdict(float))
        if lines:
            Partial = Model.env['account.partial.reconcile']
            for field, sign in (('debit_move_id', -1), ('credit_move_id', 1)):
                matched = Partial._read_group(
                    Domain('max_date', '<=', cutoffs[-1]) & Domain(field, 'in', lines.ids),
                    [field, 'max_date:day'], ['amount:sum'],
                )
                for line, when, value in matched:
                    events[line.id][bisect_left(cutoffs, fields.Date.to_date(when))] += sign * value

        currency = Model.env.company.currency_id
        for line in lines:
            # Between a reconciliation, the due date and the start of ordinary
            # arrears, the line contributes the same balance to the same band.
            due = line.date_maturity or line.date
            first = bisect_left(cutoffs, line.date)
            days = events.get(line.id, {})
            boundaries = {first, size, *days,
                          bisect_left(cutoffs, due + timedelta(days=1)),
                          bisect_left(cutoffs, due + timedelta(days=13))}
            ordered = sorted(index for index in boundaries if index >= first)
            balance = line.balance
            for index, stop in zip(ordered, ordered[1:]):
                balance += days.get(index, 0)
                if balance <= 0:
                    continue
                amount = currency.round(balance)
                band = bisect_left((0, 12), (cutoffs[index] - due).days)
                changes[band][index] += amount
                changes[band][stop] -= amount

        values = []
        for delta in changes:
            balance = 0
            band_values = []
            for change in delta[:-1]:
                balance += change
                band_values.append(currency.round(balance))
            values.append(band_values)
        return values

    def _aging_trend_payload(self, Model, domain, start, end):
        currency = Model.env.company.currency_id
        cutoffs = self._aging_trend_cutoffs(start, end)
        balances = self._aging_trend_balances(Model, domain, cutoffs)
        labels = [_('Vigente'), _('Mora temprana (1–12 días)'), _('Mora ordinaria (13+ días)')]
        colors = ['#13705E', '#BC6F16', '#A0264A']
        datasets = [
            {'label': label, 'band': band, 'color': color, 'values': values,
             'domains': [[] for cutoff in cutoffs]}
            for band, label, color, values in zip(TREND_BANDS, labels, colors, balances)
        ]
        rows = [
            {'label': (f'{cutoff:%Y-%m}' if cutoff.day == calendar.monthrange(cutoff.year, cutoff.month)[1]
                       else f'{cutoff:%d/%m/%Y}'),
             'cutoff_date': cutoff.isoformat(), 'period': cutoff.isoformat(),
             'value': currency.round(sum(values[index] for values in balances)), 'domain': []}
            for index, cutoff in enumerate(cutoffs)
        ]
        return {'rows': rows, 'value': rows[-1]['value'] if rows else 0, 'datasets': datasets,
                'finance_cutoff_date': end.isoformat()}

    def _aging_rows(self, items, currency):
        labels = [_('Corriente'), _('1–30 días'), _('31–60 días'), _('61–180 días'), _('181–360 días'), _('Más de 360 días')]
        amounts = [0.0] * len(labels)
        line_ids = [[] for label in labels]
        for line, amount, days in items:
            index = bisect_left(AGING_UPPER_BOUNDS, days)
            amounts[index] += amount
            line_ids[index].append(line.id)
        return [{'label': label, 'value': currency.round(amount), 'domain': [('id', 'in', ids)]}
                for label, amount, ids in zip(labels, amounts, line_ids)]

    def _aging_payload(self, Model, domain, end):
        currency = Model.env.company.currency_id
        cutoffs = (self.finance_cutoff_date, end) if self.finance_compare == 'two_cutoffs' else (end,)
        datasets = []
        for cutoff in cutoffs:
            rows = self._aging_rows(self._receivable_items(Model, domain, cutoff), currency)
            values = [row['value'] for row in rows]
            datasets.append({
                'label': cutoff.strftime('%d/%m/%Y'),
                'cutoff_date': fields.Date.to_string(cutoff),
                'total': currency.round(sum(values)),
                'values': values,
                'domains': [row['domain'] for row in rows],
            })
        payload = {
            'rows': rows,
            'value': datasets[-1]['total'],
            'finance_cutoff_date': datasets[0]['cutoff_date'],
            'finance_period': ' vs. '.join(dataset['label'] for dataset in datasets),
        }
        if self.finance_compare == 'two_cutoffs':
            payload.update({
                'finance_compare': 'two_cutoffs',
                'finance_second_cutoff_date': datasets[-1]['cutoff_date'],
                'bar_mode': 'grouped',
                'datasets': datasets,
            })
        return payload

    def _financial_payload(self, filters):
        Model, domain, company = self._finance_base(filters)
        start, end = self._finance_period(filters)
        common = {'rows': [], 'value': 0, 'currency': company.currency_id.name,
                  'finance_metric': self.finance_metric or '', 'finance_period': f'{start:%d/%m/%Y} – {end:%d/%m/%Y}',
                  'finance_company': company.name}
        if self.widget_type == 'financial_statement':
            return {**common, **self._income_statement(Model, domain, start, end)}
        metric = self.finance_metric
        if metric in {'ar_turnover', 'ar_days'}:
            common['currency'] = False
            common['number_units'] = 'none'
            common['value_unit'] = 'times' if metric == 'ar_turnover' else 'days'
        if metric in SNAPSHOT_METRICS | {'ar_aging_trend'}:
            common['finance_note'] = _('Saldos positivos pendientes al corte; se reconstruyen las conciliaciones de esa fecha. Los anticipos sin aplicar no se compensan entre clientes.')
            if metric == 'ar_aging':
                return {**common, **self._aging_payload(Model, domain, end)}
            if metric == 'ar_cutoff':
                return {**common, 'value': end.strftime('%d/%m/%Y'), 'currency': False, 'finance_period': '',
                        'finance_cutoff_date': end.isoformat()}
            if metric == 'ar_aging_trend':
                return {**common, **self._aging_trend_payload(Model, domain, start, end)}
            items = self._receivable_items(Model, domain, end)
            common.update({'finance_cutoff_date': end.isoformat(), 'finance_period': end.strftime('%d/%m/%Y')})
            if metric in SNAPSHOT_BANDS:
                common['value'] = company.currency_id.round(sum(
                    amount for line, amount, days in items if _in_age_range(days, SNAPSHOT_BANDS[metric])
                ))
            if metric == 'ar_detail':
                common['value'] = company.currency_id.round(sum(amount for line, amount, days in items))
                labels = [('customer', 'Cliente', False), ('invoice', 'Documento', False),
                          ('due', 'Vencimiento', False), ('days', 'Días vencida', True), ('balance', 'Saldo al corte', True)]
                paths = {'customer': 'partner_id', 'invoice': 'move_id', 'due': 'date_maturity'}
                common['columns'] = [{'key': key, 'label': label, 'numeric': numeric, 'field_path': paths.get(key, False), 'currency': company.currency_id.name if key == 'balance' else False,
                                      'decimal_places': 0 if key == 'days' else 2} for key, label, numeric in labels]
                rows = []
                for line, amount, days in sorted(items, key=lambda item: (item[0].date_maturity or item[0].date, item[0].id)):
                    due = line.date_maturity or line.date
                    rows.append({
                        'label': line.move_id.name, 'value': amount, 'domain': [('id', '=', line.id)],
                        'cells': [line.partner_id.display_name or '', line.move_id.name, due.strftime('%d/%m/%Y'), days, amount],
                        'sort_values': {2: due.isoformat()},
                    })
                common['rows'] = rows
        else:
            numbers = self._finance_numbers(Model, domain, start, end)
            common['value'] = numbers[metric]
            common['finance_note'] = (_('Sin base suficiente para calcular el indicador.') if numbers[metric] is None else
                                      _('Ventas a crédito sin impuestos / promedio de cartera inicial y final. Días según la duración del período.'))
            if self.widget_type != 'kpi':
                if (end.year - start.year) * 12 + end.month - start.month >= 60:
                    raise ValidationError(_('Seleccione hasta cinco años para la evolución mensual de cartera.'))
                cursor = start
                while cursor <= end:
                    last = min(end, cursor.replace(day=calendar.monthrange(cursor.year, cursor.month)[1]))
                    values = self._finance_numbers(Model, domain, cursor, last)
                    common['rows'].append({'label': f'{cursor:%Y-%m}', 'value': values[metric],
                                           'domain': [('date', '>=', str(cursor)), ('date', '<=', str(last))]})
                    cursor = last + timedelta(days=1)
        return common

    def _statement_bucket(self, account):
        kind, code = account.account_type, account.code or ''
        prefixes = self.finance_account_prefixes
        if kind not in INCOME_TYPES:
            return False
        if kind == 'expense_direct_cost':
            return 'production' if code.startswith(tuple(prefixes['production'])) else 'costs'
        if kind == 'expense_depreciation':
            return 'depreciation'
        for key in ('gains', 'tax', 'nonoperating', 'selling', 'administration'):
            if code.startswith(tuple(prefixes[key])):
                return key
        return 'operating_income' if kind == 'income' else 'other_income' if kind == 'income_other' else 'other_expense'

    def _income_statement(self, Model, domain, start, end):
        rounded = Model.env.company.currency_id.round
        periods = [('current', start, end)]
        if self.finance_compare == 'previous_year':
            periods.append(('previous', start - relativedelta(years=1), end - relativedelta(years=1)))
        amounts, accounts = {}, {}
        for key, low, high in periods:
            rows = Model._read_group(domain & Domain('date', '>=', low) & Domain('date', '<=', high)
                                     & Domain('account_id.account_type', 'in', INCOME_TYPES), ['account_id'], ['balance:sum'])
            for account, balance in rows:
                accounts[account.id] = account
                amounts[(key, account.id)] = rounded(balance or 0.0)
        groups = {}
        for account in accounts.values():
            bucket = self._statement_bucket(account)
            groups.setdefault(bucket, []).append(account)
        def leaf(key, label, section=False):
            members = sorted(groups.get(key, []), key=lambda account: account.code or '')
            sign = -1 if key in {'operating_income', 'other_income', 'gains'} else 1
            children = [{'id': f'{key}_{account.id}', 'label': f'{account.code} {account.name}', 'kind': 'account',
                         'values': [sign * amounts.get((period_key, account.id), 0) for period_key, low, high in periods],
                         'domain': [('account_id', '=', account.id)]} for account in members]
            return {'id': key, 'label': label, 'kind': 'section' if section else 'line', 'children': children,
                    'values': [rounded(sum(item['values'][index] for item in children)) for index in range(len(periods))],
                    'domain': [('account_id', 'in', [account.id for account in members])]}
        incomes = [leaf('operating_income', _('Operacionales')), leaf('other_income', _('No operacionales'))]
        expenses = [leaf('administration', _('Operacionales de administración')), leaf('selling', _('Operacionales de ventas')),
                    leaf('depreciation', _('Depreciaciones y amortizaciones')), leaf('nonoperating', _('No operacionales')),
                    leaf('other_expense', _('Otros gastos operacionales'))]
        def total(key, label, children, kind='total'):
            return {'id': key, 'label': label, 'kind': kind,
                    'values': [rounded(sum(child['values'][index] for child in children)) for index in range(len(periods))]}
        income_total, expense_total = total('income_total', _('Total ingresos'), incomes), total('expense_total', _('Total gastos'), expenses)
        costs, production, gains, tax = (leaf('costs', _('Costos de ventas'), True), leaf('production', _('Costos de producción o de operación'), True),
                                         leaf('gains', _('Ganancias y pérdidas'), True), leaf('tax', _('Impuesto de renta y complementarios'), True))
        pretax = {'id': 'pretax', 'label': _('Resultado neto antes de impuestos'), 'kind': 'result',
                  'values': [rounded(income_total['values'][i] - expense_total['values'][i] - costs['values'][i] - production['values'][i] + gains['values'][i])
                             for i in range(len(periods))]}
        net = {'id': 'net', 'label': _('Resultado neto'), 'kind': 'result',
               'values': [rounded(pretax['values'][i] - tax['values'][i]) for i in range(len(periods))]}
        return {'rows': [{'id': 'income', 'label': _('Ingresos'), 'kind': 'section', 'children': [*incomes, income_total], 'expanded': True},
                         {'id': 'expenses', 'label': _('Gastos'), 'kind': 'section', 'children': [*expenses, expense_total], 'expanded': True},
                         costs, production, gains, pretax, tax, net],
                'finance_columns': [{'key': key, 'label': str(high.year), 'period': f'{low:%d/%m/%Y} – {high:%d/%m/%Y}',
                                     'date_from': str(low), 'date_to': str(high)} for key, low, high in periods],
                'finance_note': _('Solo asientos registrados. Clasificación por tipo de cuenta y prefijos configurables del plan contable. Valores en moneda de la compañía.')}

    @api.model
    def get_detail_action(self, widget_id, row_domain=None, filters=None):
        widget = self.browse(int(widget_id)).exists()
        if widget and (widget.finance_metric or widget.widget_type == 'financial_statement'):
            widget.check_access('read')
            filters = filters or {}
            Model, domain, company = widget._finance_base(filters)
            start, end = widget._finance_period(filters)
            metric = widget.finance_metric
            bounds = SNAPSHOT_BANDS.get(metric)
            comparison = widget.finance_compare == 'two_cutoffs'
            trend = metric == 'ar_aging_trend'
            if (comparison or trend) and filters.get('finance_cutoff_date'):
                cutoffs = (widget.finance_cutoff_date, widget.finance_second_cutoff_date) if comparison else widget._aging_trend_cutoffs(start, end)
                selected = filters['finance_cutoff_date']
                end = next((cutoff for cutoff in cutoffs if fields.Date.to_string(cutoff) == selected), None)
                if not end:
                    raise ValidationError(_('Seleccione uno de los cortes configurados para consultar el detalle.'))
            if trend and filters.get('finance_age_band'):
                band = filters['finance_age_band']
                if not isinstance(band, str) or band not in TREND_BANDS:
                    raise ValidationError(_('Seleccione un tramo válido de la evolución de cartera.'))
                bounds = TREND_BANDS[band]
            if widget.widget_type == 'financial_statement':
                domain &= Domain('date', '>=', start) & Domain('date', '<=', end) & Domain('account_id.account_type', 'in', INCOME_TYPES)
            elif metric == 'credit_sales':
                domain &= Domain('date', '>=', start) & Domain('date', '<=', end) & Domain('account_id.account_type', 'in', ['income', 'income_other'])
                credit_moves = [move.id for move, value in Model._read_group(domain & Domain('move_id.move_type', 'in', ['out_invoice', 'out_refund']), ['move_id'], ['balance:sum'])
                                if (move.reversed_entry_id or move).invoice_date and (move.reversed_entry_id or move).invoice_date_due > (move.reversed_entry_id or move).invoice_date]
                domain &= Domain('move_id', 'in', credit_moves)
            else:
                operator, date_limit = ('<', start) if metric == 'ar_opening' else ('<=', end)
                domain &= Domain('account_id.account_type', '=', 'asset_receivable') & Domain('date', operator, date_limit)
                if metric in SNAPSHOT_METRICS or trend:
                    items = widget._receivable_items(Model, domain, end)
                    domain &= Domain('id', 'in', [line.id for line, amount, days in items
                                                  if not bounds or _in_age_range(days, bounds)])
            if row_domain:
                domain &= Domain(row_domain)
            name = f'{widget.name} · {end:%d/%m/%Y}' if comparison or trend else widget.name
            return {'type': 'ir.actions.act_window', 'name': name, 'res_model': Model._name, 'view_mode': 'list,form',
                    'views': [[False, 'list'], [False, 'form']], 'domain': list(domain), 'context': {'create': False}}
        return super().get_detail_action(widget_id, row_domain, filters)
