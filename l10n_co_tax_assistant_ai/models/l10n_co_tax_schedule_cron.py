# -*- coding: utf-8 -*-
"""
Scheduled runs: on a fixed day of the month or some days before the due date, the
assistant computes the return of the last closed period. A return not yet approved is
recomputed; an approved or filed one is never touched, only reported.
"""
import logging
from datetime import timedelta

from odoo import _, api, fields, models

from .l10n_co_tax_form import MUNICIPAL_FORM_TYPES
from .l10n_co_tax_year import PERIOD_MONTHS

_logger = logging.getLogger(__name__)


class L10nCoTaxSchedule(models.Model):
    _inherit = 'l10n_co.tax.schedule'

    def _get_periodicity(self):
        self.ensure_one()
        config = self.config_id
        if self.form_type == 'f350':
            return 'monthly'
        if self.form_type == 'f300':
            return config.iva_periodicity
        tax_return = self.env['l10n_co.tax.return'].new({
            'form_type': self.form_type, 'city_id': self.city_id.id, 'company_id': config.company_id.id})
        return tax_return._get_municipal_periodicity(config) or 'bimonthly'

    def _get_target_period(self, today):
        """(year, periodicity, period) of the last period closed before ``today``."""
        periodicity = self._get_periodicity()
        months = PERIOD_MONTHS[periodicity]
        year, period = today.year, (today.month - 1) // months  # period before the current one
        if period == 0:
            year, period = year - 1, 12 // months
        return year, periodicity, period

    def _should_run(self, today, due_date):
        self.ensure_one()
        last = self.last_run and fields.Datetime.to_datetime(self.last_run).date()
        if self.trigger == 'day':
            start = today.replace(day=self.day_of_month)
            return today >= start and (not last or last < start)
        if not due_date:
            return False
        start = due_date - timedelta(days=self.days_before)
        return start <= today <= due_date and (not last or last < start)

    def _run(self, today):
        self.ensure_one()
        config = self.config_id
        Return = self.env['l10n_co.tax.return'].with_user(config.user_id).with_company(config.company_id)
        year, periodicity, period = self._get_target_period(today)
        city = self.city_id if self.form_type in MUNICIPAL_FORM_TYPES else self.env['res.city']
        tax_return = Return.search([
            ('company_id', '=', config.company_id.id), ('form_type', '=', self.form_type), ('city_id', '=', city.id),
            ('year', '=', year), ('periodicity', '=', periodicity), ('period', '=', period), ('superseded', '=', False),
        ], limit=1)
        if not tax_return:
            tax_return = Return.create({
                'company_id': config.company_id.id, 'form_type': self.form_type, 'city_id': city.id,
                'year': year, 'periodicity': periodicity, 'period': period,
            })
        if not self._should_run(today, tax_return.due_date):
            if not tax_return.line_ids:
                tax_return.unlink()
            return
        user = self.user_id or config._get_review_user()
        if tax_return.state in ('draft', 'review'):
            tax_return._compute_return()
            tax_return._review_lines(use_ai=True)
            summary = _('Declaración calculada por el asistente')
            note = _('%(name)s quedó calculada. Revise los avisos y los controles antes de enviarla a aprobación. '
                     'Vence el %(due)s.', name=tax_return.name, due=tax_return.due_date or '-')
        else:
            summary = _('Declaración ya aprobada')
            note = _('%s ya está aprobada o presentada: el asistente no la recalcula. Si la contabilidad cambió, '
                     'cree una versión nueva.', tax_return.name)
        tax_return.activity_schedule('mail.mail_activity_data_todo', user_id=user.id, summary=summary, note=note,
                                     date_deadline=tax_return.due_date or today)
        self.last_run = fields.Datetime.now()

    @api.model
    def _cron_run_schedules(self):
        today = fields.Date.context_today(self)
        schedules = self.search([('active', '=', True), ('config_id.enabled', '=', True)])
        for schedule in schedules:
            try:
                with self.env.cr.savepoint():
                    schedule._run(today)
            except Exception as error:  # noqa: BLE001 - one failing schedule must not stop the others
                _logger.exception('Tax assistant schedule %s failed', schedule.id)
                config = schedule.config_id
                config.activity_schedule(
                    'mail.mail_activity_data_warning', user_id=config._get_review_user().id,
                    summary=_('Falló la declaración programada'),
                    note=_('%(form)s: %(error)s', form=dict(schedule._fields['form_type'].selection)[schedule.form_type],
                           error=error))
