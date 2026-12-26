from collections import defaultdict
from datetime import date, datetime, time, timedelta
from typing import NamedTuple

from pytz import timezone

from odoo import _, models
from odoo.exceptions import AccessError
from odoo.fields import Date, Domain
from odoo.tools.intervals import Intervals


DAY = timedelta(days=1)


class EmploymentPeriod(NamedTuple):
    start: date
    end: date
    calendar_id: int
    cause: str = ''


class BiPayrollStaff(models.AbstractModel):
    _name = 'bi.payroll.staff'
    _description = 'Indicadores de personal para el tablero de nómina'

    def _readable_model(self, model_name, fields):
        if model_name in self.env:
            model = self.env[model_name]
            if model.has_access('read') and all(
                field in model._fields and model._has_field_access(model._fields[field], 'read')
                for field in fields
            ):
                return model
        return None

    def _staff_versions(self, company, end):
        fields = ('employee_id', 'date_version', 'department_id', 'resource_calendar_id')
        version = self._readable_model('hr.version', (*fields, 'company_id'))
        history = defaultdict(list)
        if version is None:
            return history, False, False

        contract_fields = ('contract_date_start', 'contract_date_end')
        departure_fields = ('departure_date', 'departure_reason_id')
        has_contracts = self._readable_model('hr.version', contract_fields) is not None
        has_departures = self._readable_model('hr.version', departure_fields) is not None
        domain = Domain('date_version', '<=', end + DAY)
        if has_contracts:
            fields += contract_fields
            domain |= Domain('contract_date_start', '<=', end + DAY)
        if has_departures:
            fields += departure_fields
            domain |= Domain('departure_date', '<=', end)
        domain &= Domain('company_id', '=', company.id) & Domain('employee_id', '!=', False)
        for row in version.search_read(domain, fields, order='date_version, id', load=None):
            history[row['employee_id']].append(row)
        return history, has_contracts, has_departures

    def _staff_periods(self, company, end, history, has_versions, has_departures):
        periods = defaultdict(list)
        contract_fields = ('employee_id', 'date_start', 'date_end', 'resource_calendar_id')
        contracts = self._readable_model('hr.contract', (*contract_fields, 'company_id', 'state'))
        has_settlements = contracts is not None and self._readable_model(
            'hr.contract', ('settlement_date', 'settlement_type'),
        ) is not None
        departures = self._staff_departures(history) if has_departures else {}

        if contracts is not None:
            domain = [
                ('company_id', '=', company.id), ('state', 'in', ['open', 'close']),
                ('employee_id', '!=', False), ('date_start', '<=', end + DAY),
            ]
            fields = (*contract_fields, 'state')
            if has_settlements:
                fields += ('settlement_date', 'settlement_type')
            for row in contracts.with_context(active_test=False).search_read(domain, fields, load=None):
                if not row['date_start']:
                    continue
                settlement = row.get('settlement_date') if row['state'] == 'close' else False
                date_end = row['date_end'] or settlement or date.max
                cause = ''
                if settlement or row['state'] == 'close':
                    settlement_type = row.get('settlement_type')
                    if settlement_type == 'nolab':
                        continue
                    if settlement_type == 'vol':
                        cause = 'voluntary'
                    elif settlement_type in {'causa', 'n_causa', 'unil'}:
                        cause = 'involuntary'
                if date_end >= row['date_start']:
                    periods[row['employee_id']].append(EmploymentPeriod(
                        row['date_start'], date_end, row['resource_calendar_id'], cause,
                    ))

        if has_versions:
            for employee_id, rows in history.items():
                if employee_id in periods:
                    continue
                for row in rows:
                    if row['contract_date_start']:
                        periods[employee_id].append(EmploymentPeriod(
                            row['contract_date_start'], row['contract_date_end'] or date.max, 0,
                        ))
        for employee_id, employees_periods in periods.items():
            for index, period in enumerate(employees_periods):
                departure = next((
                    day for day in departures.get(employee_id, {}) if period.start <= day <= period.end
                ), None)
                if departure:
                    employees_periods[index] = period._replace(
                        end=departure, cause=departures[employee_id][departure] or period.cause,
                    )
        return periods, contracts is not None or has_versions, bool(has_settlements or has_departures)

    def _staff_departures(self, history):
        resigned = self.env.ref('hr.departure_resigned', raise_if_not_found=False)
        fired = self.env.ref('hr.departure_fired', raise_if_not_found=False)
        causes = {}
        if resigned:
            causes[resigned.id] = 'voluntary'
        if fired:
            causes[fired.id] = 'involuntary'

        return {
            employee_id: dict(sorted(
                (row['departure_date'], causes.get(row['departure_reason_id'], ''))
                for row in rows if row['departure_date']
            ))
            for employee_id, rows in history.items()
        }

    @staticmethod
    def _staff_continuous_periods(periods):
        merged = []
        for period in sorted(set(periods), key=lambda item: (item.start, item.end, item.cause)):
            if not merged or (period.start - merged[-1].end).days > 1:
                merged.append(period)
                continue
            current = merged[-1]
            if period.end > current.end or (period.end == current.end and not current.cause):
                merged[-1] = current._replace(end=period.end, cause=period.cause)
        return merged

    @staticmethod
    def _staff_version_at(rows, day):
        return next((row for row in reversed(rows) if row['date_version'] <= day), {})

    def _staff_calendar_hours(self, company, start, end, calendar_ids):
        calendar_model = self._readable_model('resource.calendar', ('tz', 'flexible_hours'))
        if calendar_model is None:
            return {}
        calendar_hours = {}
        for calendar in calendar_model.search([('id', 'in', list(calendar_ids))]):
            if calendar.flexible_hours:
                continue
            calendar_tz = timezone(calendar.tz or 'UTC')
            first = calendar_tz.localize(datetime.combine(start, time.min))
            last = calendar_tz.localize(datetime.combine(end + DAY, time.min))
            try:
                intervals = calendar._work_intervals_batch(first, last, tz=calendar_tz, domain=[
                    ('resource_id', '=', False), ('time_type', '=', 'leave'),
                    ('company_id', 'in', [False, company.id]),
                ])[False]
            except AccessError:
                continue
            intervals_by_day = defaultdict(list)
            for interval in intervals:
                intervals_by_day[interval[0].date()].append(interval)
            calendar_hours[calendar.id] = {
                day: sum((finish - begin).total_seconds() for begin, finish, _attendance in Intervals(items)) / 3600
                for day, items in intervals_by_day.items()
            }
        return calendar_hours

    def _staff_absences(self, company, start, end, workdays):
        leave_model = self._readable_model(
            'hr.leave', ('contract_id', 'company_id', 'leave_type_id', 'date_start', 'date_end'),
        )
        line_model = self._readable_model('hr.leave.line', ('date', 'leave_id', 'state', 'is_rest_or_dayoff'))
        if leave_model is None or line_model is None or self._readable_model(
            'hr.leave.type', ('category_type',),
        ) is None or self._readable_model('hr.contract', ('employee_id',)) is None:
            return None, set()

        leaves = leave_model.search([
            ('company_id', '=', company.id),
            ('leave_type_id.category_type', 'in', ['SICKNESS', 'AT_EP', 'NO_PAY']),
            ('contract_id', '!=', False), ('date_start', '<=', end), ('date_end', '>=', start),
        ])
        if not leaves:
            return set(), set()
        employees = {leave.id: leave.contract_id.employee_id.id for leave in leaves}
        absences = set()
        unknown = set()
        rows = line_model.search_read([
            ('leave_id', 'in', leaves.ids), ('date', '>=', start), ('date', '<=', end),
            ('state', 'in', ['validated', 'paid']), ('is_rest_or_dayoff', '=', False),
        ], ('leave_id', 'date'), load=None)
        for row in rows:
            point = (employees[row['leave_id']], row['date'])
            if point not in workdays:
                unknown.add(point)
            elif workdays[point]:
                absences.add(point)
        return absences, unknown

    def _staff_vacancies(self, company, start, end):
        fields = ('request_date', 'department_id', 'vacancy_qty', 'state', 'final_start_date')
        requisition_model = self._readable_model(
            'hr.personnel.requisition', (*fields, 'company_id'),
        )
        contract_fields = ('requisition_id', 'employee_id', 'date_start')
        contract_model = self._readable_model('hr.contract', (*contract_fields, 'state', 'company_id'))
        if requisition_model is None or contract_model is None:
            return None

        requisitions = {
            row['id']: row for row in requisition_model.search_read([
                ('company_id', '=', company.id), ('request_date', '<=', end),
                ('state', 'in', ['recruiting', 'done', 'cancel']),
            ], fields, load=None)
        }
        filled = defaultdict(dict)
        contract_domain = [
            ('company_id', '=', company.id), ('state', 'in', ['open', 'close']),
            ('requisition_id', 'in', list(requisitions)), ('employee_id', '!=', False),
            ('date_start', '!=', False),
        ]
        if self._readable_model('hr.contract', ('settlement_type',)) is not None:
            contract_domain.append(('settlement_type', '!=', 'nolab'))
        for row in contract_model.with_context(active_test=False).search_read(
            contract_domain, contract_fields, order='date_start, id', load=None,
        ):
            requisition_id = row['requisition_id']
            if row['date_start'] >= requisitions[requisition_id]['request_date']:
                filled[requisition_id].setdefault(row['employee_id'], row['date_start'])

        by_department = defaultdict(lambda: [0, 0])
        for requisition_id, row in requisitions.items():
            start_dates = list(filled[requisition_id].values())
            if not start_dates and row['state'] == 'done' and row['vacancy_qty'] == 1 and row['final_start_date']:
                start_dates = [row['final_start_date']]
            for start_date in start_dates[:row['vacancy_qty']]:
                if max(start, row['request_date']) <= start_date <= end:
                    totals = by_department[row['department_id'] or 0]
                    totals[0] += 1
                    totals[1] += (start_date - row['request_date']).days
        return by_department

    def _facts(self, company, start, end):
        end = min(end, Date.context_today(self))
        if start > end:
            return {'departments': {}, 'note': _('El período aún no ha comenzado.')}

        history, has_versions, has_departures = self._staff_versions(company, end)
        periods, has_contracts, has_causes = self._staff_periods(
            company, end, history, has_versions, has_departures,
        )
        vacancies = self._staff_vacancies(company, start, end)

        calendars = {period.calendar_id for items in periods.values() for period in items}
        calendars.update(row['resource_calendar_id'] for rows in history.values() for row in rows)
        calendar_hours = self._staff_calendar_hours(company, start, end, calendars - {False})
        totals = defaultdict(lambda: {
            'opening': 0 if has_contracts else None, 'closing': 0 if has_contracts else None,
            'exits': 0 if has_contracts else None, 'hires': 0 if has_contracts else None,
            'early_exits': 0 if has_contracts else None,
            'voluntary': 0 if has_causes else None, 'involuntary': 0 if has_causes else None,
            'tenure_days': 0.0 if has_contracts else None,
            'scheduled_days': 0.0 if has_contracts else None, 'absence_days': None,
            'ordinary_hours': 0.0 if has_contracts else None,
            'filled_vacancies': 0 if vacancies is not None else None,
            'cover_days': 0 if vacancies is not None else None,
        })
        workdays = {}
        department_for_day = {}
        beginning = start - DAY if start > date.min else date.min
        for employee_id, items in periods.items():
            versions = history.get(employee_id, [])
            items.sort(key=lambda period: (period.start, period.end), reverse=True)
            for period in self._staff_continuous_periods(items):
                if period.start <= beginning < period.end:
                    totals[self._staff_version_at(versions, beginning).get('department_id') or 0]['opening'] += 1
                if period.start <= end < period.end:
                    department = totals[self._staff_version_at(versions, end).get('department_id') or 0]
                    department['closing'] += 1
                    department['tenure_days'] += (end - period.start).days
                if start <= period.start <= end:
                    totals[self._staff_version_at(versions, period.start).get('department_id') or 0]['hires'] += 1
                if start <= period.end <= end:
                    department = totals[self._staff_version_at(versions, period.end).get('department_id') or 0]
                    department['exits'] += 1
                    department['early_exits'] += (period.end - period.start).days < 90
                    if has_causes and period.cause:
                        department[period.cause] += 1

                day = max(start, period.start)
                while day <= min(end, period.end):
                    version = self._staff_version_at(versions, day)
                    department_id = version.get('department_id') or 0
                    contract = next(item for item in items if item.start <= day <= item.end)
                    calendar_id = contract.calendar_id or version.get('resource_calendar_id')
                    scheduled = calendar_hours.get(calendar_id)
                    department_for_day[employee_id, day] = department_id
                    department = totals[department_id]
                    if scheduled is None:
                        department['scheduled_days'] = department['ordinary_hours'] = None
                    else:
                        hours = scheduled.get(day, 0.0)
                        workdays[employee_id, day] = hours > 0
                        if hours and department['scheduled_days'] is not None:
                            department['scheduled_days'] += 1
                            department['ordinary_hours'] += hours
                    day += DAY

        for department_id, (filled, days) in (vacancies or {}).items():
            totals[department_id].update(filled_vacancies=filled, cover_days=days)

        if has_contracts:
            absences, unknown_absences = self._staff_absences(company, start, end, workdays)
            if absences is not None:
                for department in totals.values():
                    department['absence_days'] = 0.0
                for point in absences:
                    totals[department_for_day[point]]['absence_days'] += 1
                for point in unknown_absences:
                    department_id = department_for_day.get(point)
                    if department_id is not None:
                        totals[department_id]['absence_days'] = None

        department_model = self._readable_model('hr.department', ('name',))
        labels = {}
        if department_model is not None:
            labels = {
                row['id']: row['name'] for row in department_model.with_context(active_test=False).search_read(
                    [('id', 'in', list(totals))], ('name',),
                )
            }
        for department_id, department in totals.items():
            department['label'] = labels.get(department_id) or _('Sin departamento')

        return {
            'departments': dict(totals),
            'note': _(
                'Plantilla al cierre anterior y al corte, descontando los retiros del día. Los retiros '
                'incluyen finalizaciones sin un contrato consecutivo. Los días y horas ordinarias programados usan '
                'horarios y festivos registrados. Las ausencias incluyen incapacidades y permisos sin paga '
                'aprobados en días programados. El cubrimiento va desde la solicitud hasta el ingreso.'
            ),
        }
