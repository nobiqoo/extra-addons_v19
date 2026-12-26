# -*- coding: utf-8 -*-
"""
Computation engine of the provision review.

Per contract and concept it reads, with aggregated SQL, the provisions, payments and
consumptions of the paid payslips, takes the opening balance from the last approved
review (or from the history when there is none), simulates the settlement at the
cutoff date with the payroll engine of hr_payroll_co inside a savepoint that is rolled
back, and reads the accounting balance of the provision account by partner.
"""
import json
import logging
import time
from collections import defaultdict
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL, float_round

from odoo.addons.utilities_collection import orm
from odoo.addons.utilities_collection.time import days360

_logger = logging.getLogger(__name__)

WAGE_TYPES = {'reg': 'ordinario', 'int': 'integral', 'apr': 'aprendiz'}
# SENA apprentices in the teaching phase and Decree 055 students: no social benefits
NO_BENEFITS_FISCAL_TYPES = ('12', '23')
LOG_FIELDS = ('date_from', 'date_to', 'worked_days', 'no_pay_leave_days', 'paternal_license_days',
              'total_salary', 'total_variable', 'total_subsidy', 'total_base', 'total',
              'amount_average_day', 'holidays_days_left', 'ibd', 'rate', 'contract_duration')
CRON_TIME_BUDGET = 600  # seconds of work per cron run, below the Odoo.sh worker limits
# Accrual cycle in months: cesantías and their interest by calendar year, prima by semester.
# Vacations have no cycle: they accrue from the start of the contract.
CYCLE_MONTHS = {'cesantias': 12, 'intereses': 12, 'prima': 6}
# Payments of the previous year: last year's balance always; the consignment to the fund and
# the interest when paid in the payroll of January or February (as hr_payroll_co computes them)
PREVIOUS_YEAR_CODES = ('CESLY', 'ICESLY')
CONSIGNMENT_CODES = ('CES', 'ICES')


class _SimulationRollback(Exception):
    """Raised to roll back the savepoint of the simulated settlement."""


class HrProvisionReview(models.Model):
    _inherit = 'hr.provision.review'

    # ------------------------------------------------------------------
    # Contracts in scope
    # ------------------------------------------------------------------

    def _get_contracts(self):
        """Contracts with activity in the period, plus closed contracts that still carry a balance."""
        self.ensure_one()
        Contract = self.env['hr.contract'].with_context(active_test=False)
        domain = [
            ('company_id', '=', self.company_id.id),
            ('date_start', '<=', self.date_to),
            ('state', 'in', ('open', 'close')),
        ]
        if self.employee_ids:
            domain.append(('employee_id', 'in', self.employee_ids.ids))
        if self.department_ids:
            domain.append(('employee_id.department_id', 'in', self.department_ids.ids))
        if self.contract_type_ids:
            domain.append(('contract_type_id', 'in', self.contract_type_ids.ids))
        contracts = Contract.search(domain)
        active = contracts.filtered(lambda c: not self._settled_before_period(c))
        retired = contracts - active
        if retired:
            retired = retired.filtered(lambda c: c.id in self._contracts_with_balance(retired, active))
        return (active | retired).sorted(lambda c: (c.employee_id.id, c.id))

    def _contract_end(self, contract):
        """Date the contract ended: settlement date, or end date of a closed contract."""
        if contract.settlement_date:
            return contract.settlement_date
        if contract.state == 'close':
            return contract.date_end or contract.date_start
        return False

    def _is_retired(self, contract):
        end = self._contract_end(contract)
        return bool(end and end <= self.date_to)

    def _settled_before_period(self, contract):
        end = self._contract_end(contract)
        return bool(end and end < self.date_from)

    def _contracts_with_balance(self, contracts, active):
        """
        Ids of the contracts settled before the period whose employee still has an accounting
        balance in the provision accounts. The payroll history is not used: it may start after
        the hiring, so it does not tell the balance of old contracts. Employees with another
        contract in the review are left out: the balance is shown on that contract.
        """
        latest = {}
        for contract in contracts.filtered(lambda c: c.employee_id not in active.employee_id).sorted(
                lambda c: self._contract_end(c)):
            latest[contract.employee_id.id] = contract
        keys = defaultdict(set)
        for contract in latest.values():
            for concept in self.concept_ids.filtered('provision_code'):
                account, partner = self._get_provision_account(contract, concept)
                if account and partner:
                    keys[(account.id, partner)].add(contract.id)
        result = set()
        for key, balance in self._accounting_balances(keys, self.date_to).items():
            if abs(balance) > (self.tolerance_amount or 1):
                result |= keys[key]
        return result

    def _find_previous_review(self):
        return self.search([
            ('company_id', '=', self.company_id.id),
            ('state', '=', 'approved'),
            ('date_to', '=', self.date_from - timedelta(days=1)),
            ('id', '!=', self.id or 0),
        ], order='approved_date desc', limit=1)

    # ------------------------------------------------------------------
    # Batch orchestration
    # ------------------------------------------------------------------

    def _get_provision_model(self):
        simple = self.env['ir.config_parameter'].sudo().get_param('hr_payroll_co.compute_simple_provisions')
        return 'percentage' if simple and simple not in ('False', '0') else 'consolidation'

    def _prepare_compute(self, contracts):
        self.ensure_one()
        Issue = self.env['hr.provision.review.issue']
        kept = Issue.search([('review_id', '=', self.id), ('state', 'in', ('justified', 'corrected')),
                             ('origin', '=', 'rule')])
        snapshot = self._json_loads(self.justification_snapshot, [])
        snapshot += [{
            'employee_id': issue.line_id.employee_id.id or False,
            'concept': issue.line_id.concept_id.code or False,
            'rule': issue.rule_code,
            'state': issue.state,
            'justification': issue.justification,
            'user_id': issue.user_id.id,
            'date': fields.Datetime.to_string(issue.resolution_date) if issue.resolution_date else False,
        } for issue in kept]
        self.env['hr.provision.ai.thread'].search([('review_id', '=', self.id), ('line_id', '!=', False)]).write(
            {'line_id': False})
        self.with_context(provision_unlock=True).line_ids.unlink()
        self.with_context(provision_unlock=True).issue_ids.unlink()
        self.with_context(provision_unlock=True).move_ids.unlink()
        self.write({
            'state': 'computing',
            'previous_review_id': self._find_previous_review().id,
            'provision_model': self._get_provision_model(),
            'pending_contract_ids': json.dumps(contracts.ids),
            'justification_snapshot': json.dumps(snapshot),
            'progress': 0.0,
            'progress_message': _('0 de %s contratos', len(contracts)),
            'compute_error': False,
            'computed_by': self.env.uid,
        })

    def _process_pending_batches(self, deadline=None, commit=False, max_batches=None, batch_size=None):
        """Process the pending batches until done, the deadline (cron) or the number of batches."""
        self.ensure_one()
        processed = 0
        pending = self._json_loads(self.pending_contract_ids, [])
        total = len(pending) + len(self.line_ids.contract_id)
        Contract = self.env['hr.contract'].with_context(active_test=False)
        while pending:
            if commit:
                # Visible while the batch runs: tells a slow batch from a job that never started
                self.write({'progress_message': _('%(done)s de %(total)s contratos · lote en proceso desde %(time)s',
                                                  done=total - len(pending), total=total,
                                                  time=fields.Datetime.context_timestamp(
                                                      self, fields.Datetime.now()).strftime('%H:%M'))})
                self.env.cr.commit()
            size = batch_size or self.batch_size
            batch, pending = pending[:size], pending[size:]
            contracts = Contract.browse(batch).exists()
            self._compute_batch(contracts)
            done = total - len(pending)
            self.write({
                'pending_contract_ids': json.dumps(pending),
                'progress': 100.0 * done / total if total else 100.0,
                'progress_message': _('%(done)s de %(total)s contratos', done=done, total=total),
            })
            if commit:
                self.env.cr.commit()
            processed += 1
            if deadline and time.monotonic() > deadline and pending:
                return False
            if max_batches and processed >= max_batches and pending:
                return False
        self._finalize_compute()
        if commit:
            self.env.cr.commit()
        return True

    def _cron_compute_reviews(self):
        deadline = time.monotonic() + CRON_TIME_BUDGET
        reviews = self.search([('state', '=', 'computing')], order='write_date')
        for review in reviews:
            user = review.computed_by or self.env.user
            review = review.with_user(user).with_company(review.company_id)
            try:
                finished = review._process_pending_batches(deadline=deadline, commit=True)
            except Exception as e:  # noqa: BLE001 - one review must not block the others
                self.env.cr.rollback()
                _logger.exception("Provision review %s: compute failed", review.id)
                review.sudo().write({'state': 'draft', 'compute_error': str(e), 'progress_message': _('Error')})
                review.sudo().message_post(body=_("El cálculo falló: %s", e))
                review._notify_user(user, _('Revisión de provisiones'),
                                    _('El cálculo de %(name)s falló: %(error)s', name=review.name, error=e),
                                    sticky=True, notification_type='danger')
                self.env.cr.commit()
                continue
            if not finished:
                self.env.ref('odone_payroll_provision_review.ir_cron_provision_review_compute')._trigger()
                return

    # ------------------------------------------------------------------
    # Data readers (aggregated SQL)
    # ------------------------------------------------------------------

    def _concept_code_map(self):
        """Payroll code -> list of (provision concept, kind)."""
        mapping = defaultdict(list)
        leave_map = defaultdict(list)
        for concept in self.concept_ids:
            if concept.provision_code:
                mapping[concept.provision_code].append((concept, 'provision'))
            for code in concept._get_payment_codes():
                mapping[code].append((concept, 'payment'))
            for category in concept._get_leave_categories():
                leave_map[category].append((concept, 'consumption'))
        return mapping, leave_map

    def _first_posted_payslip_date(self):
        """Start of the first paid payslip with journal entry: from then on payroll posts to accounting."""
        self.env.cr.execute(SQL("""
            SELECT MIN(pp.start)
              FROM hr_payslip hp
              JOIN hr_period pp ON pp.id = hp.period_id
             WHERE hp.state = 'paid' AND hp.move_id IS NOT NULL AND hp.company_id = %s
        """, self.company_id.id))
        return self.env.cr.fetchone()[0]

    def _fetch_movements(self, contracts, date_from, date_to):
        """
        Provision, payment and consumption lines of paid payslips, by payslip and code.

        Leave lines (vacations enjoyed or paid in money) carry no payroll concept, only the leave.
        They consume the provision when their leave type debits the provision account: the rest
        days of the vacations go to the expense. Once payroll posts to accounting, a paid payslip
        without journal entry (e.g. the informative ones of type Other) does not move the provision.
        """
        mapping, leave_map = self._concept_code_map()
        if not contracts or not (mapping or leave_map):
            return []
        conditions = [
            SQL("hp.state = 'paid'"),
            SQL("hp.contract_id IN %s", tuple(contracts.ids)),
            SQL('pp."end" <= %s', date_to),
            SQL("(hc.code IN %s OR hlt.category_type IN %s)",
                tuple(mapping) or ('',), tuple(leave_map) or ('',)),
        ]
        if date_from:
            conditions.append(SQL('pp."end" >= %s', date_from))
        first_posted = self._first_posted_payslip_date()
        if first_posted:
            conditions.append(SQL('(hp.move_id IS NOT NULL OR pp."end" < %s)', first_posted))
        query = SQL("""
            SELECT hp.contract_id, hp.id, pp.name, pp.start, pp."end", hc.code, hlt.category_type,
                   CASE WHEN hpl.is_rest_or_dayoff THEN hl.holidays_leave_type_id ELSE hl.leave_type_id END,
                   SUM(hpl.total)
              FROM hr_payslip_line hpl
              JOIN hr_payslip hp ON hp.id = hpl.payslip_id
              JOIN hr_period pp ON pp.id = hp.period_id
         LEFT JOIN hr_concept hc ON hc.id = hpl.concept_id
         LEFT JOIN hr_leave hl ON hl.id = hpl.leave_id
         LEFT JOIN hr_leave_type hlt ON hlt.id = hl.leave_type_id
             WHERE %s
          GROUP BY 1, 2, 3, 4, 5, 6, 7, 8
          ORDER BY pp."end", hp.id
        """, SQL(" AND ").join(conditions))
        self.env.cr.execute(query)
        Contract = self.env['hr.contract'].with_context(active_test=False)
        consumes = {}
        rows = []
        for contract_id, payslip_id, period_name, start, end, code, category, leave_type_id, total \
                in self.env.cr.fetchall():
            targets = list(mapping.get(code, []))
            if category and category in leave_map and not any(kind == 'payment' for __, kind in targets):
                for concept, kind in leave_map[category]:
                    key = (contract_id, concept.id, leave_type_id)
                    if key not in consumes:
                        consumes[key] = self._leave_consumes_provision(
                            Contract.browse(contract_id), concept, leave_type_id)
                    if consumes[key]:
                        targets.append((concept, kind))
            for concept, kind in targets:
                if kind == 'provision' and (total or 0) < 0:
                    kind = 'adjustment'
                signed = total if kind in ('provision', 'adjustment') else -total
                rows.append({
                    'contract_id': contract_id, 'payslip_id': payslip_id, 'period': period_name,
                    'start': start, 'end': end, 'code': code, 'concept': concept, 'kind': kind,
                    'amount': total or 0.0, 'signed': signed or 0.0,
                })
        return rows

    def _leave_consumes_provision(self, contract, concept, leave_type_id):
        """The leave lines of this type are debited to the provision account of the concept."""
        if not leave_type_id:
            return False
        account, __ = self._get_provision_account(contract, concept)
        if not account or not contract.contract_type_id:
            return True
        leave_type = self.env['hr.leave.type'].sudo().browse(leave_type_id)
        field = f'{contract.contract_type_id.type_class}_{contract.contract_type_id.section}_debit'
        debit = leave_type[field] if field in leave_type._fields else False
        return not debit or debit == account

    # ------------------------------------------------------------------
    # Accrual cycles
    # ------------------------------------------------------------------

    def _cycle_start(self, concept, day):
        """First day of the accrual cycle of the concept that contains the day (None: no cycle)."""
        months = CYCLE_MONTHS.get(concept.code)
        if not months:
            return None
        return day.replace(month=1 if months == 12 or day.month <= 6 else 7, day=1)

    def _split_ledger(self, concept, rows, cutoff):
        """
        (opening balance, rows of the cycle) of a concept at the cutoff, from the payroll movements.

        Cesantías and interest accrue from January to December and prima by semester: the opening
        is what the previous cycle left to pay (its provisions less its own payments) and the rows
        are the movements of the current cycle, where the consignment of January pays the previous
        year. Vacations accrue from the start of the contract: the opening is the history before
        the review (or the accounting balance, see _vacation_openings).
        """
        start = self._cycle_start(concept, cutoff)
        if start is None:
            start = self.date_from
            opening = [r for r in rows if r['end'] < start]
        else:
            previous = self._cycle_start(concept, start - timedelta(days=1))
            opening = [r for r in rows if previous <= r['end'] < start
                       and not self._pays_previous_cycle(r['kind'], r['code'], r['start'].month)]
        period = [r for r in rows if start <= r['end'] <= cutoff]
        return sum(r['signed'] for r in opening), period

    def _pays_previous_cycle(self, kind, code, month):
        if kind != 'payment':
            return False
        return code in PREVIOUS_YEAR_CODES or (code in CONSIGNMENT_CODES and month <= 2)

    def _vacation_openings(self, contracts):
        """
        {(contract, concept): accounting balance the day before the review} of the vacations, for
        the contract in force that day. In the consolidation model the payroll provides the
        pending days less this balance, so the payroll history (which may start after the hiring)
        is not needed.
        """
        day = self.date_from - timedelta(days=1)
        keys = {}
        for concept in self.concept_ids.filtered(lambda c: c.provision_code and not CYCLE_MONTHS.get(c.code)):
            for contract in contracts:
                end = self._contract_end(contract)
                if contract.date_start > day or (end and end < day):
                    continue
                account, partner = self._get_provision_account(contract, concept)
                if account and partner:
                    keys[(account.id, partner)] = (contract.id, concept.id)
        balances = self._accounting_balances(keys, day)
        return {key: balances.get(account_partner, 0.0) for account_partner, key in keys.items()}

    def _accounting_balances(self, keys, day):
        """{(account, partner): credit − debit of the posted entries up to the day}."""
        if not keys:
            return {}
        self.env.cr.execute(SQL("""
            SELECT aml.account_id, aml.partner_id, SUM(aml.credit - aml.debit)
              FROM account_move_line aml
             WHERE aml.parent_state = 'posted' AND aml.date <= %s AND aml.company_id = %s
               AND aml.account_id IN %s AND aml.partner_id IN %s
          GROUP BY aml.account_id, aml.partner_id
        """, day, self.company_id.id, tuple({k[0] for k in keys}), tuple({k[1] for k in keys})))
        return {(a, p): balance or 0.0 for a, p, balance in self.env.cr.fetchall()}

    def _vacation_days(self, contract):
        """
        Vacation days pending at the cutoff: DIAS360 from the start of the contract to the cutoff,
        less suspensions, × 15 / 360, less the days enjoyed and paid up to the cutoff. Same formula
        as the holiday book of hr_payroll_co, which counts every entry, also the ones after the cutoff.
        False for apprentices (fiscal type 19): their book starts with the labor reform.
        """
        if contract.fiscal_type_id.code == '19' or not contract.date_start:
            return False
        cutoff = self._sim_date()
        enjoyed = paid = suspension = 0.0
        for entry in contract.sudo().holiday_book_ids:
            day = entry.payslip_id.period_id.end or entry.leave_id.date_start
            if not entry.initial_balance and day and day > cutoff:
                continue
            enjoyed += entry.days_enjoyed
            paid += entry.days_paid
            suspension += entry.days_suspension
        worked = days360(contract.date_start, cutoff) - suspension
        earned = worked * 15 / contract.get_benefits_days_base()
        return {
            'date_start': contract.date_start, 'cutoff': cutoff, 'worked': worked, 'suspension': suspension,
            'earned': earned, 'enjoyed': enjoyed, 'paid': paid, 'pending': earned - enjoyed - paid,
        }

    def _fetch_payslip_logs(self, payslip_ids, codes):
        """Calculation logs of hr_payroll_co by (payslip, code)."""
        if not payslip_ids or not codes:
            return {}
        columns = SQL(', ').join(SQL.identifier('log', name) for name in LOG_FIELDS)
        self.env.cr.execute(SQL("""
            SELECT log.payslip_id, hc.code, %s
              FROM hr_payslip_line_log log
              JOIN hr_concept hc ON hc.id = log.concept_id
             WHERE log.payslip_id IN %s AND hc.code IN %s
          ORDER BY log.id
        """, columns, tuple(payslip_ids), tuple(codes)))
        logs = {}
        for row in self.env.cr.fetchall():
            logs[(row[0], row[1])] = dict(zip(LOG_FIELDS, row[2:]))
        return logs

    def _fetch_unpaid_leave_days(self, contracts):
        self.env.cr.execute(SQL("""
            SELECT hl.contract_id, COUNT(hll.id)
              FROM hr_leave_line hll
              JOIN hr_leave hl ON hl.id = hll.leave_id
              JOIN hr_leave_type hlt ON hlt.id = hl.leave_type_id
             WHERE hlt.category_type = 'NO_PAY' AND hll.state IN ('validated', 'paid')
               AND hll.date BETWEEN %s AND %s AND hl.contract_id IN %s
          GROUP BY hl.contract_id
        """, self.date_from, self.date_to, tuple(contracts.ids)))
        return dict(self.env.cr.fetchall())

    def _fetch_overtime_last_year(self, contracts):
        """Overtime and surcharges paid in the 12 months before the cutoff, by contract."""
        self.env.cr.execute(SQL("""
            SELECT hp.contract_id, SUM(hpl.total)
              FROM hr_payslip_line hpl
              JOIN hr_payslip hp ON hp.id = hpl.payslip_id
              JOIN hr_period pp ON pp.id = hp.period_id
             WHERE hp.state = 'paid' AND hpl.overtime_id IS NOT NULL
               AND pp."end" > %s AND pp."end" <= %s AND hp.contract_id IN %s
          GROUP BY hp.contract_id
        """, self.date_to - timedelta(days=365), self.date_to, tuple(contracts.ids)))
        return dict(self.env.cr.fetchall())

    # ------------------------------------------------------------------
    # Simulated settlement
    # ------------------------------------------------------------------

    def _sim_date(self):
        """Cutoff of the simulation: the review date, or another one asked by the AI tool."""
        return self.env.context.get('provision_sim_date') or self.date_to

    def _get_cutoff_period(self, contract):
        Period = self.env['hr.period'].with_context(active_test=False)
        return Period.search([
            ('start', '<=', self._sim_date()), ('end', '>=', self._sim_date()),
            ('type_period', '=', contract.schedule_pay or 'MONTHLY'),
            ('company_id', 'in', (self.company_id.id, False)),
        ], order='start desc', limit=1)

    def _simulate_settlement(self, contracts):
        """
        Settle the contracts at the cutoff date with the payroll engine and read the
        result. Everything runs inside a savepoint that is always rolled back, with the
        commits of the payroll helpers disabled, so no document is left behind.

        :return: {contract_id: {'totals': {code: total}, 'logs': {code: log}, 'error': str}}
        """
        self.ensure_one()
        results = {contract.id: {'totals': {}, 'logs': {}, 'error': False} for contract in contracts}
        settlement_codes = set()
        for concept in self.concept_ids:
            settlement_codes.update(concept._get_settlement_codes())
        if not contracts or not settlement_codes:
            return results
        slip_type = self.env['hr.payslip.type'].search(
            [('category', '=', 'LIQ'), ('company_id', 'in', (self.company_id.id, False))], limit=1) \
            if 'company_id' in self.env['hr.payslip.type']._fields else \
            self.env['hr.payslip.type'].search([('category', '=', 'LIQ')], limit=1)
        if not slip_type:
            for result in results.values():
                result['error'] = _("No hay un tipo de nómina de categoría Liquidación para simular.")
            return results
        indemnity = 'indemnizacion' in self.concept_ids.mapped('code')
        by_period = defaultdict(list)
        for contract in contracts:
            period = self._get_cutoff_period(contract)
            error = False
            if not period:
                error = _("No hay periodo de nómina que contenga la fecha de corte.")
            elif not contract.journal_id:
                error = _("El contrato no tiene libro de salarios.")
            elif indemnity and contract.term in ('fijo', 'obra-labor') and not contract.date_end:
                error = _("Contrato a término fijo u obra labor sin fecha de fin: no se calcula la indemnización.")
                indemnity_error = error
                results[contract.id]['indemnity_error'] = indemnity_error
                error = False
            if error:
                results[contract.id]['error'] = error
                continue
            by_period[period].append(contract)

        payroll = self.env['hr.payslip'].sudo().with_company(self.company_id)
        for period, period_contracts in by_period.items():
            # Pending writes of the review must reach the database before the
            # savepoint, or the rollback of the simulation would discard them.
            self.env.flush_all()
            try:
                with orm.no_commit(), self.env.cr.savepoint(flush=False):
                    self._run_simulation(payroll, slip_type, period, period_contracts, results,
                                         settlement_codes, indemnity)
                    raise _SimulationRollback()
            except _SimulationRollback:
                pass
            except Exception as e:  # noqa: BLE001 - reported on the lines
                _logger.warning("Provision review %s: settlement simulation failed: %s", self.id, e)
                for contract in period_contracts:
                    results[contract.id]['error'] = str(e)
            finally:
                self.env.invalidate_all()
        return results

    def _run_simulation(self, payroll, slip_type, period, contracts, results, settlement_codes, indemnity):
        contracts = self.env['hr.contract'].sudo().browse([c.id for c in contracts])
        sim_date = self._sim_date()
        for contract in contracts:
            vals = {
                'settlement_date': min(contract.settlement_date or sim_date, sim_date),
                'settlement_period_id': period.id,
            }
            if self.env.context.get('provision_sim_wage'):
                vals['wage'] = self.env.context['provision_sim_wage']
            if indemnity:
                vals['settlement_type'] = 'n_causa' if not results[contract.id].get('indemnity_error') else 'vol'
            elif not contract.settlement_type or contract.settlement_type in ('n_causa', 'unil'):
                vals['settlement_type'] = 'vol'
            contract.write(vals)
        self.env.flush_all()
        slips = payroll.create([{
            'state': 'draft',
            'contract_id': contract.id,
            'employee_id': contract.employee_id.id,
            'liquidation_date': sim_date,
            'accounting_date': sim_date,
            'company_id': self.company_id.id,
            'period_id': period.id,
            'payslip_type_id': slip_type.id,
            'journal_id': contract.journal_id.id,
        } for contract in contracts])
        error_log = slips.compute_slip(self.env.cr)
        self.env.invalidate_all()
        slip_contract = {slip.id: slip.contract_id.id for slip in slips}
        self.env.cr.execute(SQL("""
            SELECT hpl.payslip_id, hc.code, SUM(hpl.total)
              FROM hr_payslip_line hpl
              JOIN hr_concept hc ON hc.id = hpl.concept_id
             WHERE hpl.payslip_id IN %s AND hc.code IN %s
          GROUP BY hpl.payslip_id, hc.code
        """, tuple(slips.ids), tuple(settlement_codes)))
        for payslip_id, code, total in self.env.cr.fetchall():
            results[slip_contract[payslip_id]]['totals'][code] = total or 0.0
        for (payslip_id, code), log in self._fetch_payslip_logs(slips.ids, settlement_codes).items():
            results[slip_contract[payslip_id]]['logs'][code] = log
        for slip in slips:
            if slip.error_log:
                results[slip.contract_id.id]['error'] = slip.error_log
        if error_log and not any(slip.error_log for slip in slips):
            for slip in slips:
                results[slip.contract_id.id]['error'] = error_log

    # ------------------------------------------------------------------
    # Batch computation
    # ------------------------------------------------------------------

    def _compute_batch(self, contracts):
        self.ensure_one()
        if not contracts:
            return
        previous = self.previous_review_id
        previous_closing = {}
        if previous:
            # Only vacations carry the balance of the previous review: the other concepts
            # restart with their cycle and are read again from the payroll.
            for line in previous.line_ids.filtered(
                    lambda l: l.contract_id in contracts and not CYCLE_MONTHS.get(l.concept_id.code)):
                previous_closing[(line.contract_id.id, line.concept_id.id)] = line
        movements = self._fetch_movements(contracts, None, self.date_to)
        rows_by_key = defaultdict(list)
        for row in movements:
            rows_by_key[(row['contract_id'], row['concept'].id)].append(row)
        vacation_openings = self._vacation_openings(contracts) if self.provision_model == 'consolidation' else {}
        by_key = {}
        for key, rows in rows_by_key.items():
            concept = self.concept_ids.filtered(lambda c, cid=key[1]: c.id == cid)
            opening, period = self._split_ledger(concept, rows, self.date_to)
            by_key[key] = {'opening': opening, 'period': period}

        simulation = self._simulate_settlement(contracts.filtered(lambda c: not self._is_retired(c)))
        unpaid = self._fetch_unpaid_leave_days(contracts)
        overtime = self._fetch_overtime_last_year(contracts)
        period_payslips = {row['payslip_id'] for data in by_key.values() for row in data['period']}
        provision_codes = [c.provision_code for c in self.concept_ids if c.provision_code]
        payslip_logs = self._fetch_payslip_logs(list(period_payslips), provision_codes)

        Line = self.env['hr.provision.review.line'].with_context(provision_unlock=True)
        line_vals = []
        line_extra = []
        for contract in contracts:
            sim = simulation.get(contract.id, {'totals': {}, 'logs': {}, 'error': False})
            for concept in self.concept_ids.sorted('sequence'):
                key = (contract.id, concept.id)
                data = by_key.get(key, {'opening': 0.0, 'period': []})
                if self._settled_before_period(contract):
                    # Only its accounting balance is reviewed: the payroll history may not cover it
                    data = {'opening': 0.0, 'period': []}
                previous_line = previous_closing.get(key)
                opening = previous_line.closing_balance if previous_line else data['opening']
                if not previous_line and key in vacation_openings:
                    opening = vacation_openings[key]
                vals = self._prepare_line_vals(contract, concept, opening, data['period'], sim,
                                               unpaid.get(contract.id, 0), overtime.get(contract.id, 0.0))
                if vals:
                    line_vals.append(vals)
                    line_extra.append((contract, concept, previous_line, data['period'], sim))
        lines = Line.create(line_vals)
        trace_vals, move_vals = [], []
        for line, (contract, concept, previous_line, period_rows, sim) in zip(lines, line_extra):
            trace_vals += self._prepare_trace_vals(line, contract, concept, previous_line, period_rows,
                                                   sim, payslip_logs)
            move_vals += [{
                'review_id': self.id,
                'line_id': line.id,
                'payslip_id': row['payslip_id'],
                'date': row['end'],
                'period_name': row['period'],
                'code': row['code'],
                'kind': row['kind'],
                'amount': row['signed'],
            } for row in period_rows]
        self.env['hr.provision.review.trace'].with_context(provision_unlock=True).create(trace_vals)
        self.env['hr.provision.review.move'].with_context(provision_unlock=True).create(move_vals)
        self._evaluate_rules(lines)

    def _prepare_line_vals(self, contract, concept, opening, period_rows, sim, unpaid_days, overtime):
        type_class = contract.contract_type_id.type_class or 'reg'
        fiscal_code = contract.fiscal_type_id.code if contract.fiscal_type_id else False
        provision = sum(r['signed'] for r in period_rows if r['kind'] == 'provision')
        adjustments = sum(r['signed'] for r in period_rows if r['kind'] == 'adjustment')
        payments = -sum(r['signed'] for r in period_rows if r['kind'] in ('payment', 'consumption'))
        closing = opening + provision + adjustments - payments
        retired = self._is_retired(contract)
        applicable = (type_class != 'int' or concept.applies_to_integral) and fiscal_code not in NO_BENEFITS_FISCAL_TYPES
        has_activity = bool(period_rows) or abs(opening) > 0.005
        if concept.informative:
            if retired or not applicable:
                return False
        elif not applicable and not has_activity:
            return False
        elif retired and not has_activity and not self._settled_before_period(contract):
            # Contracts settled before the period are here for their accounting balance
            return False

        settlement_codes = concept._get_settlement_codes()
        recomputed = sum(sim['totals'].get(code, 0.0) for code in settlement_codes)
        log = next((sim['logs'][code] for code in settlement_codes if code in sim['logs']), {})
        simulated = not retired and not sim.get('error')
        error = sim.get('error') or (concept.informative and sim.get('indemnity_error')) or False
        vacation_days = False
        if concept.code == 'vacaciones' and simulated:
            vacation_days = self._vacation_days(contract)
        if vacation_days:
            # Value of the days pending at the cutoff, at the daily rate of the simulated settlement
            book_days = log.get('holidays_days_left') or 0.0
            daily = log.get('amount_average_day') or log.get('total_base') or (
                recomputed / book_days if book_days else 0.0)
            if abs(vacation_days['pending'] - book_days) > 0.001:
                recomputed = float_round(daily * vacation_days['pending'], 2)
        if retired:
            recomputed = 0.0
        if concept.informative:
            closing = opening = provision = adjustments = payments = 0.0
        monthly = defaultdict(float)
        for row in period_rows:
            if row['kind'] in ('provision', 'adjustment'):
                monthly[row['end'].strftime('%Y-%m')] += row['signed']
        # The history record of the hiring date is the initial wage, not a change
        wage_changes = contract.wage_history_ids.filtered(
            lambda w: self.date_from <= w.date <= self.date_to and w.date != contract.date_start)
        diff = (recomputed - closing) if (simulated or retired) and not concept.informative else 0.0
        return {
            'review_id': self.id,
            'contract_id': contract.id,
            'employee_id': contract.employee_id.id,
            'department_id': contract.employee_id.department_id.id,
            'analytic_account_id': self._main_analytic_account(contract),
            'contract_type_id': contract.contract_type_id.id,
            'concept_id': concept.id,
            'provision_model': self.provision_model,
            'date_start': contract.date_start,
            'settlement_date': contract.settlement_date if retired else False,
            'retired': retired,
            'wage': self._wage_at(contract, self.date_to),
            'wage_type': WAGE_TYPES.get(type_class, 'ordinario'),
            'fiscal_type_code': fiscal_code,
            'variable_avg': (log.get('total_variable') or 0.0),
            'transport_aid_included': bool(log.get('total_subsidy')),
            'transport_aid_amount': log.get('total_subsidy') or 0.0,
            'base_amount': log.get('total_base') or 0.0,
            'days_worked': log.get('worked_days') or 0.0,
            'days_unpaid': log.get('no_pay_leave_days') or 0.0,
            'unpaid_leave_days_period': unpaid_days,
            'salary_changed': bool(wage_changes),
            'overtime_last_year': overtime,
            'opening_balance': opening,
            'period_provision': provision,
            'adjustments': adjustments,
            'payments': payments,
            'closing_balance': closing,
            'recomputed_obligation': recomputed,
            'simulated': simulated,
            'simulation_error': error,
            'diff_recomputed': float_round(diff, 2),
            'vacation_days_pending': vacation_days['pending'] if vacation_days else (
                contract.days_left if concept.code == 'vacaciones' else 0.0),
            'monthly_provisions': json.dumps(dict(sorted(monthly.items()))),
            'informative': concept.informative,
        }

    def _wage_at(self, contract, day):
        """Salary in force on the day, from the salary history (the contract keeps the current one)."""
        history = contract.wage_history_ids.filtered(lambda w: w.date <= day)
        return max(history, key=lambda w: w.date).wage if history else contract.wage

    def _wage_changes_text(self, contract):
        """Salary changes of the year of the cutoff; the ones after the cutoff do not count."""
        fmt = self._fmt
        start = max(self.date_to.replace(month=1, day=1), contract.date_start)
        changes = contract.wage_history_ids.filtered(
            lambda w: w.date >= start and w.date != contract.date_start).sorted('date')
        if not changes:
            return ''
        text = ' · ' + _('cambios de salario: %s', ', '.join(
            f'{w.date} {fmt(w.wage)}' + (_(' (posterior al corte, no se tiene en cuenta)') if w.date > self.date_to else '')
            for w in changes))
        return text

    def _main_analytic_account(self, contract):
        distribution = contract.analytic_distribution or {}
        if not distribution:
            return False
        key = max(distribution, key=lambda k: distribution[k] or 0)
        account_id = int(str(key).split(',')[0])
        return self.env['account.analytic.account'].browse(account_id).exists().id

    # ------------------------------------------------------------------
    # Trace
    # ------------------------------------------------------------------

    def _fmt(self, value):
        return '{:,.2f}'.format(value or 0.0).replace(',', 'X').replace('.', ',').replace('X', '.')

    def _prepare_trace_vals(self, line, contract, concept, previous_line, period_rows, sim, payslip_logs):
        fmt = self._fmt
        steps = []

        def add(code, label, formula, result, inputs=None, source_model=False, source_ids=None, legal_ref=False):
            steps.append({
                'line_id': line.id,
                'sequence': len(steps) + 1,
                'step_code': code,
                'label': label,
                'formula': formula,
                'inputs': json.dumps(inputs or {}, default=str, ensure_ascii=False),
                'result': result,
                'source_model': source_model,
                'source_ids': json.dumps(source_ids or []),
                'legal_ref': legal_ref or False,
            })

        add('contract', _('Datos del contrato'),
            _('Ingreso %(start)s · salario al %(cutoff)s %(wage)s (%(type)s) · tipo %(ctype)s · modelo %(model)s%(changes)s',
              start=contract.date_start, cutoff=self.date_to, wage=fmt(line.wage), type=line.wage_type,
              ctype=contract.contract_type_id.display_name or '-',
              model=dict(self._fields['provision_model'].selection).get(self.provision_model),
              changes=self._wage_changes_text(contract)),
            line.wage, {'date_start': contract.date_start, 'wage': line.wage,
                        'fiscal_type': line.fiscal_type_code},
            'hr.contract', [contract.id])
        cycle_start = self._cycle_start(concept, self.date_to)
        if concept.informative:
            pass
        elif previous_line:
            add('opening', _('Saldo inicial'),
                _('Saldo final de la revisión aprobada %s', previous_line.review_id.name),
                line.opening_balance, {}, 'hr.provision.review.line', [previous_line.id])
        elif cycle_start:
            previous_start = self._cycle_start(concept, cycle_start - timedelta(days=1))
            add('opening', _('Saldo del ciclo anterior'),
                _('Σ provisiones − Σ pagos parciales y de liquidación del %(start)s al %(end)s (lo que dejó por pagar; '
                  'su consignación o pago se descuenta abajo). Acumulado del ciclo desde el %(cycle)s',
                  start=previous_start, end=cycle_start - timedelta(days=1), cycle=cycle_start),
                line.opening_balance)
        elif self.provision_model == 'consolidation' and concept.code == 'vacaciones':
            add('opening', _('Saldo inicial'),
                _('Saldo contable de la provisión del empleado al %s: la nómina provisiona los días pendientes '
                  'menos este saldo', self.date_from - timedelta(days=1)),
                line.opening_balance)
        else:
            add('opening', _('Saldo inicial'),
                _('Σ provisiones − Σ pagos y consumos de las nóminas pagadas hasta el %s',
                  self.date_from - timedelta(days=1)),
                line.opening_balance)
        for row in period_rows:
            log = payslip_logs.get((row['payslip_id'], row['code']), {})
            if row['kind'] in ('provision', 'adjustment'):
                label = _('Provisión %s', row['period']) if row['kind'] == 'provision' else _('Ajuste %s', row['period'])
                formula = self._provision_formula(concept, log, row['amount'])
            elif row['kind'] == 'payment':
                label = _('Pago %(code)s %(period)s', code=row['code'], period=row['period'])
                formula = _('Descarga el acumulado: −%s', fmt(row['amount']))
            else:
                label = _('Consumo %(code)s %(period)s', code=row['code'] or _('vacaciones'), period=row['period'])
                formula = _('Vacaciones disfrutadas o pagadas: −%s', fmt(row['amount']))
            add(row['kind'], label, formula, row['signed'], log, 'hr.payslip', [row['payslip_id']],
                concept.legal_ref if row['kind'] in ('provision', 'adjustment') else False)
        if not concept.informative:
            add('closing', _('Saldo final provisionado'),
                _('%(o)s + %(p)s %(a)s − %(pay)s = %(c)s', o=fmt(line.opening_balance), p=fmt(line.period_provision),
                  a=('%s %s' % ('+' if line.adjustments >= 0 else '−', fmt(abs(line.adjustments)))),
                  pay=fmt(line.payments), c=fmt(line.closing_balance)),
                line.closing_balance)
        if line.retired:
            add('recomputed', _('Obligación al corte'),
                _('Contrato liquidado el %s: la obligación es cero', line.settlement_date),
                0.0, legal_ref=concept.legal_ref)
        elif line.simulated:
            codes = concept._get_settlement_codes()
            log = next((sim['logs'][code] for code in codes if code in sim['logs']), {})
            days = concept.code == 'vacaciones' and self._vacation_days(contract)
            if days:
                add('vacation_days', _('Días de vacaciones pendientes al corte'),
                    _('DIAS360(%(start)s; %(cutoff)s) %(worked)s − suspensiones %(susp)s × 15/360 = %(earned)s días − '
                      'disfrutados %(enjoyed)s − pagados en dinero %(paid)s = %(pending)s días pendientes '
                      '(libro de vacaciones de la nómina hoy: %(book)s)',
                      start=days['date_start'], cutoff=days['cutoff'], worked=fmt(days['worked'] + days['suspension']),
                      susp=fmt(days['suspension']), earned=fmt(days['earned']), enjoyed=fmt(days['enjoyed']),
                      paid=fmt(days['paid']), pending=fmt(days['pending']),
                      book=fmt(log.get('holidays_days_left'))),
                    days['pending'], days, 'hr.contract', [contract.id], concept.legal_ref)
                log = dict(log, holidays_days_left=days['pending'])
            add('recomputed', _('Obligación recalculada (liquidación simulada al %s)', self.date_to),
                self._settlement_formula(concept, log, line.recomputed_obligation, sim['totals'], codes, contract),
                line.recomputed_obligation, log, legal_ref=concept.legal_ref)
        else:
            add('recomputed', _('Obligación recalculada'),
                _('No se pudo simular la liquidación: %s', line.simulation_error or '-'), 0.0)
        if not concept.informative and (line.simulated or line.retired):
            add('difference', _('Diferencia contra la obligación'),
                _('%(r)s − %(c)s = %(d)s', r=fmt(line.recomputed_obligation), c=fmt(line.closing_balance),
                  d=fmt(line.diff_recomputed)),
                line.diff_recomputed)
        return steps

    def _provision_formula(self, concept, log, amount):
        fmt = self._fmt
        if not log:
            return _('Valor provisionado por la nómina: %s (sin log de cálculo)', fmt(amount))
        if self.provision_model == 'percentage':
            return _('Base %(base)s × %(rate)s %% = %(total)s · días %(days)s',
                     base=fmt(log.get('total_base') or log.get('ibd')), rate=fmt(log.get('rate')),
                     total=fmt(amount), days=fmt(log.get('worked_days')))
        if concept.code == 'vacaciones' and log.get('holidays_days_left'):
            target = (log.get('total_base') or 0.0) * (log.get('holidays_days_left') or 0.0)
            return _('Objetivo: promedio día %(day)s × %(left)s días pendientes = %(target)s − saldo contable anterior '
                     '%(before)s = %(total)s',
                     day=fmt(log.get('total_base')), left=fmt(log.get('holidays_days_left')), target=fmt(target),
                     before=fmt(target - amount), total=fmt(amount))
        accrued = (log.get('total_base') or 0.0) * (log.get('worked_days') or 0.0) / 360.0
        return _('Causado al corte: base %(base)s × %(days)s días / 360 = %(accrued)s − provisionado antes '
                 '%(before)s = %(total)s',
                 base=fmt(log.get('total_base')), days=fmt(log.get('worked_days')), accrued=fmt(accrued),
                 before=fmt(accrued - amount), total=fmt(amount))

    def _settlement_formula(self, concept, log, total, totals, codes, contract=None):
        """Text of the obligation: how the base is built (salary, variable salary and transport aid) and the days."""
        fmt = self._fmt
        detail = ' + '.join(f"{code} {fmt(totals.get(code))}" for code in codes if code in totals) or '0'
        if not log:
            return _('%(detail)s = %(total)s', detail=detail, total=fmt(total))
        base, days = log.get('total_base') or 0.0, log.get('worked_days') or 0.0
        if concept.code == 'vacaciones':
            text = self._vacation_base_text(contract, log)
        elif concept.code == 'intereses':
            text = _('Cesantías %(base)s × %(days)s días × 12 %% / 360', base=fmt(base), days=fmt(days))
        elif concept.code == 'indemnizacion':
            text = _('Salario día %(base)s × %(days)s días (art. 64 CST)', base=fmt(base), days=fmt(days))
        else:
            text = self._benefit_base_text(contract, log)
        if log.get('no_pay_leave_days'):
            text += _(' · descuenta %s días no remunerados', fmt(log.get('no_pay_leave_days')))
        return _('%(text)s → %(detail)s = %(total)s', text=text, detail=detail, total=fmt(total))

    def _benefit_base_text(self, contract, log):
        """Cesantías and prima: (salary + variable salary + transport aid) × 30 / days = base; base × days / 360."""
        fmt = self._fmt
        salary, variable = log.get('total_salary') or 0.0, log.get('total_variable') or 0.0
        aid, base, days = log.get('total_subsidy') or 0.0, log.get('total_base') or 0.0, log.get('worked_days') or 0.0
        accrued = base * days / 360.0
        if not (salary or variable or aid):
            return _('Base %(base)s × %(days)s días / 360 = %(accrued)s', base=fmt(base), days=fmt(days),
                     accrued=fmt(accrued))
        earned = salary + variable + aid
        text = _('Del %(start)s al %(end)s (%(days)s días): salario %(salary)s + variable salarial %(variable)s + '
                 'auxilio de transporte %(aid)s = %(earned)s',
                 start=log.get('date_from') or '-', end=log.get('date_to') or '-', days=fmt(days),
                 salary=fmt(salary), variable=fmt(variable), aid=fmt(aid), earned=fmt(earned))
        if days > 30:
            text += _(' → base mensual %(earned)s × 30 / %(days)s días = %(base)s', earned=fmt(earned),
                      days=fmt(days), base=fmt(base))
        else:
            text += _(' → base mensual %s', fmt(base))
        text += _(' → %(base)s × %(days)s días / 360 = %(accrued)s', base=fmt(base), days=fmt(days),
                  accrued=fmt(accrued))
        if variable and contract and log.get('date_from') and log.get('date_to'):
            text += self._variable_detail_text(contract, log['date_from'], log['date_to'])
        return text

    def _vacation_base_text(self, contract, log):
        """Vacations: monthly average of the last year (salary + variable salary) / 30 × pending days."""
        fmt = self._fmt
        day = log.get('amount_average_day') or log.get('total_base') or 0.0
        left = log.get('holidays_days_left') or 0.0
        text = _('Valor día %(day)s (base mensual %(month)s / 30) × %(left)s días pendientes',
                 day=fmt(day), month=fmt(day * 30), left=fmt(left))
        cutoff = self._sim_date()
        start = max(cutoff - relativedelta(years=1) + timedelta(days=1), contract.date_start) if contract else None
        if not start:
            return text
        lines = self._variable_salary_lines(contract, start, cutoff)
        variable = sum(amount for __, amount in lines)
        if variable:
            worked = days360(start, cutoff)
            monthly = variable * 30 / worked if worked >= 30 else variable
            text += _(' · base mensual = salario %(salary)s + variable salarial del %(start)s al %(end)s %(variable)s '
                      '× 30 / %(days)s días = %(monthly)s',
                      salary=fmt(day * 30 - monthly), start=start, end=cutoff, variable=fmt(variable),
                      days=fmt(worked), monthly=fmt(monthly))
            text += self._variable_detail_text(contract, start, cutoff, lines)
        else:
            text += _(' · sin salario variable en el último año: la base es el salario')
        return text

    def _variable_detail_text(self, contract, date_from, date_to, lines=None):
        lines = lines if lines is not None else self._variable_salary_lines(contract, date_from, date_to)
        if not lines:
            return ''
        return _(' · Variable salarial: %s', ' + '.join(f'{name} {self._fmt(amount)}' for name, amount in lines))

    def _variable_salary_lines(self, contract, date_from, date_to):
        """Salary items other than the basic salary paid in the dates (commissions, overtime, surcharges...)."""
        self.env.cr.execute(SQL("""
            SELECT hpl.name, SUM(hpl.total)
              FROM hr_payslip_line hpl
              JOIN hr_payslip hp ON hp.id = hpl.payslip_id
              JOIN hr_period pp ON pp.id = hp.period_id
         LEFT JOIN hr_concept hc ON hc.id = hpl.concept_id
             WHERE hp.state = 'paid' AND hp.contract_id = %s
               AND pp."end" BETWEEN %s AND %s
               AND hpl.category IN ('earnings', 'comp_earnings', 'o_salarial_earnings')
               AND (hc.code IS NULL OR hc.code NOT IN ('BASICO', 'PRIMA_CONV'))
          GROUP BY hpl.name
            HAVING SUM(hpl.total) != 0
          ORDER BY SUM(hpl.total) DESC
        """, contract.id, date_from, date_to))
        return self.env.cr.fetchall()

    # ------------------------------------------------------------------
    # Accounting reconciliation and closing
    # ------------------------------------------------------------------

    def _get_provision_account(self, contract, concept):
        """(account, partner) of the provision of the concept for the contract."""
        if not concept.provision_code:
            return self.env['account.account'], False
        payroll_concept = self.env['hr.concept'].sudo().search(
            [('code', '=', concept.provision_code), ('company_id', 'in', (self.company_id.id, False))],
            order='company_id', limit=1)
        if not payroll_concept or not contract.contract_type_id:
            return self.env['account.account'], False
        account = payroll_concept._get_credit_account_concept(contract)
        partner = payroll_concept.get_partner_id(contract)
        return account, partner

    def _reconcile_accounting(self):
        """
        Accounting balance by account and partner, compared with the provisioned balance.

        Cesantías, interest and prima are compared within their cycle (year or semester of the
        cutoff): the part of the account that comes from previous cycles is kept apart in
        accounting_prior_balance and raises its own alert. Vacations are compared accumulated.
        """
        self.ensure_one()
        lines = self.line_ids.filtered(lambda l: not l.informative)
        groups = defaultdict(lambda: self.env['hr.provision.review.line'])
        for line in lines:
            account, partner = self._get_provision_account(line.contract_id, line.concept_id)
            line.with_context(provision_unlock=True).write({
                'account_id': account.id, 'partner_id': partner or False})
            if account and partner:
                groups[(account.id, partner)] |= line
        balances = self._accounting_balances_count(groups)
        priors = self._accounting_prior_balances(groups)
        manual = self._manual_entries(groups)
        trace_vals = []
        Trace = self.env['hr.provision.review.trace'].with_context(provision_unlock=True)
        for key, group in groups.items():
            account_id, partner_id = key
            total, count = balances.get(key, (0.0, 0))
            prior = priors.get(key, 0.0)
            balance = total - prior
            # Payroll side of the cycle: the closing less what the previous cycle left to pay
            provisioned = sum(group.mapped('closing_balance')) - sum(
                self._previous_cycle_pending(line) for line in group)
            diff = float_round(balance - provisioned, 2)
            shared = len(group) > 1
            cycle_start = self._cycle_start(group[0].concept_id, self.date_to)
            for index, line in enumerate(group.sorted(lambda l: l.concept_id.sequence)):
                line.with_context(provision_unlock=True).write({
                    'accounting_total': total,
                    'accounting_prior_balance': prior,
                    'accounting_balance': balance,
                    'diff_accounting': diff,
                    'accounting_group_leader': index == 0,
                    'accounting_shared': shared,
                    'manual_entries': self._manual_entries_text(manual.get(key)),
                    'manual_entries_amount': sum(entry[2] for entry in manual.get(key, [])),
                })
                if cycle_start:
                    formula = _('Σ créditos − débitos de %(account)s, tercero %(partner)s, al %(date)s (%(count)s apuntes)'
                                '%(shared)s: %(total)s, de los que %(prior)s son de antes del %(start)s (nóminas por '
                                'su periodo, sin la consignación del año anterior) → del ciclo %(balance)s − '
                                'provisionado en el ciclo %(prov)s = %(diff)s',
                                account=line.account_id.display_name, partner=line.partner_id.display_name,
                                date=self.date_to, count=count,
                                shared=_(' · cuenta compartida por %s conceptos', len(group)) if shared else '',
                                total=self._fmt(total), prior=self._fmt(prior), start=cycle_start,
                                balance=self._fmt(balance), prov=self._fmt(provisioned), diff=self._fmt(diff))
                else:
                    formula = _('Σ créditos − débitos de %(account)s, tercero %(partner)s, al %(date)s '
                                '(%(count)s apuntes)%(shared)s: %(balance)s − provisionado %(prov)s = %(diff)s',
                                account=line.account_id.display_name, partner=line.partner_id.display_name,
                                date=self.date_to, count=count,
                                shared=_(' · cuenta compartida por %s conceptos', len(group)) if shared else '',
                                balance=self._fmt(balance), prov=self._fmt(provisioned), diff=self._fmt(diff))
                if manual.get(key):
                    formula += ' · ' + _('Asientos que no vienen de nómina: %s', self._manual_entries_text(manual[key]))
                trace_vals.append({
                    'line_id': line.id,
                    'sequence': 90,
                    'step_code': 'accounting',
                    'label': _('Saldo contable'),
                    'formula': formula,
                    'result': balance,
                    'source_model': 'account.move.line',
                    'source_ids': json.dumps({'account_id': account_id, 'partner_id': partner_id}),
                })
        Trace.create(trace_vals)
        for line in lines.filtered(lambda l: not l.account_id):
            line.with_context(provision_unlock=True).write({'accounting_group_leader': True})

    def _manual_entries(self, groups):
        """
        {(account, partner): [(entry, date, credit − debit, label)]} of the entries that do not come from a
        payslip, in the dates the review compares: from the start of the cycle (vacations: of the review)
        to the cutoff. They are the usual cause of a difference against the accounting.
        """
        by_start = defaultdict(set)
        for key, group in groups.items():
            by_start[self._cycle_start(group[0].concept_id, self.date_to) or self.date_from].add(key)
        result = defaultdict(list)
        for start, keys in by_start.items():
            self.env.cr.execute(SQL("""
                SELECT aml.account_id, aml.partner_id, am.name, aml.date, aml.credit - aml.debit,
                       COALESCE(aml.name, am.ref, '')
                  FROM account_move_line aml
                  JOIN account_move am ON am.id = aml.move_id
                 WHERE aml.parent_state = 'posted' AND aml.date BETWEEN %s AND %s
                   AND aml.company_id = %s AND aml.account_id IN %s AND aml.partner_id IN %s
                   AND NOT EXISTS (SELECT 1 FROM hr_payslip hp WHERE hp.move_id = aml.move_id)
              ORDER BY aml.date, aml.id
            """, start, self.date_to, self.company_id.id, tuple({k[0] for k in keys}), tuple({k[1] for k in keys})))
            for account_id, partner_id, name, day, amount, label in self.env.cr.fetchall():
                if (account_id, partner_id) in keys:
                    result[(account_id, partner_id)].append((name, day, amount or 0.0, label))
        return result

    def _manual_entries_text(self, entries, limit=5):
        if not entries:
            return False
        text = '; '.join(
            _('%(entry)s del %(date)s, %(kind)s %(amount)s «%(label)s»', entry=name, date=day,
              kind=_('crédito') if amount >= 0 else _('débito'), amount=self._fmt(abs(amount)), label=label)
            for name, day, amount, label in entries[:limit])
        if len(entries) > limit:
            text += _(' y %s más', len(entries) - limit)
        return text

    def _previous_cycle_pending(self, line):
        """What the previous cycle left to pay at the cutoff, on the payroll side."""
        if not self._cycle_start(line.concept_id, self.date_to):
            return 0.0
        paid = sum(m.amount for m in line.move_ids
                   if self._pays_previous_cycle(m.kind, m.code, m.date.month))
        return line.opening_balance + paid

    def _accounting_balances_count(self, groups):
        """{(account, partner): (credit − debit, number of entries)} at the cutoff."""
        if not groups:
            return {}
        self.env.cr.execute(SQL("""
            SELECT aml.account_id, aml.partner_id, SUM(aml.credit - aml.debit), COUNT(aml.id)
              FROM account_move_line aml
             WHERE aml.parent_state = 'posted' AND aml.date <= %s
               AND aml.company_id = %s AND aml.account_id IN %s AND aml.partner_id IN %s
          GROUP BY aml.account_id, aml.partner_id
        """, self.date_to, self.company_id.id, tuple({k[0] for k in groups}), tuple({k[1] for k in groups})))
        return {(a, p): (b or 0.0, n) for a, p, b, n in self.env.cr.fetchall()}

    def _accounting_prior_balances(self, groups):
        """
        {(account, partner): part of the balance at the cutoff from previous cycles}. Payroll
        entries count by the period of their payslip (a December payslip posted in January
        belongs to December), and the debits of the payslips that pay the previous year (the
        consignment of January) also belong to it.
        """
        by_start = defaultdict(dict)
        for key, group in groups.items():
            start = self._cycle_start(group[0].concept_id, self.date_to)
            if start:
                by_start[start][key] = group
        result = {}
        for start, keys in by_start.items():
            payslips = {m.payslip_id.id for group in keys.values() for line in group for m in line.move_ids
                        if m.payslip_id and self._pays_previous_cycle(m.kind, m.code, m.date.month)}
            self.env.cr.execute(SQL("""
                SELECT aml.account_id, aml.partner_id, SUM(aml.credit - aml.debit)
                  FROM account_move_line aml
             LEFT JOIN LATERAL (
                        SELECT MAX(pp."end") AS period_end, BOOL_OR(hp.id IN %s) AS pays_previous
                          FROM hr_payslip hp
                          JOIN hr_period pp ON pp.id = hp.period_id
                         WHERE hp.move_id = aml.move_id
                   ) slip ON TRUE
                 WHERE aml.parent_state = 'posted' AND aml.date <= %s
                   AND aml.company_id = %s AND aml.account_id IN %s AND aml.partner_id IN %s
                   AND (COALESCE(slip.period_end, aml.date) < %s OR (aml.debit > 0 AND slip.pays_previous))
              GROUP BY aml.account_id, aml.partner_id
            """, tuple(payslips) or (0,), self.date_to, self.company_id.id, tuple({k[0] for k in keys}),
                tuple({k[1] for k in keys}), start))
            for account_id, partner_id, balance in self.env.cr.fetchall():
                if (account_id, partner_id) in keys:
                    result[(account_id, partner_id)] = balance or 0.0
        return result

    def _finalize_compute(self):
        self.ensure_one()
        self._reconcile_accounting()
        self._evaluate_rules(self.line_ids, final=True)
        restored = self._restore_justifications()
        errors = self.line_ids.filtered('simulation_error')
        self.write({
            'state': 'computed',
            'progress': 100.0,
            'progress_message': _('Calculada'),
            'pending_contract_ids': False,
            'justification_snapshot': False,
            'computed_date': fields.Datetime.now(),
            'compute_error': '\n'.join(sorted({f"{l.employee_id.name}: {l.simulation_error}" for l in errors})[:50])
            or False,
        })
        self.flush_recordset()
        self.invalidate_recordset(['issue_count', 'issue_error_count', 'issue_warning_count'])
        body = Markup('%s') % _(
            "Revisión calculada: %(lines)s líneas, %(errors)s errores y %(warnings)s advertencias abiertas; "
            "%(restored)s justificaciones conservadas.",
            lines=len(self.line_ids), errors=self.issue_error_count, warnings=self.issue_warning_count,
            restored=restored)
        self.message_post(body=body)
        user = self.computed_by or self.env.user
        self._notify_user(user, _('Revisión de provisiones'),
                          _('%(name)s calculada: %(errors)s errores y %(warnings)s advertencias.',
                            name=self.name, errors=self.issue_error_count, warnings=self.issue_warning_count))

    def _restore_justifications(self):
        snapshot = self._json_loads(self.justification_snapshot, [])
        if not snapshot:
            return 0
        index = {}
        for item in snapshot:
            index[(item['employee_id'], item['concept'], item['rule'])] = item
        restored = 0
        for issue in self.issue_ids.filtered(lambda i: i.state == 'open' and i.origin == 'rule'):
            item = index.get((issue.line_id.employee_id.id or False, issue.line_id.concept_id.code or False,
                              issue.rule_code))
            if not item:
                continue
            issue.with_context(provision_unlock=True, mail_notrack=True).write({
                'state': item['state'],
                'justification': item['justification'],
                'user_id': item['user_id'],
                'resolution_date': item['date'] or fields.Datetime.now(),
            })
            restored += 1
        return restored

    def _check_can_compute(self):
        if not self.env['hr.payslip.type'].search_count([('category', '=', 'LIQ')]):
            raise UserError(_("Configure un tipo de nómina de categoría Liquidación: la revisión lo usa "
                              "para simular la obligación al corte."))
