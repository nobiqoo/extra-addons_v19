# -*- coding: utf-8 -*-
"""
Read-only tools of the provision assistant.

The model only sees the review of the request being processed (taken from the
context, never from the arguments), with the access rights of the user who asked.
Employees go out with their pseudonym when the company enables it.
"""
import functools
import json
import logging
import time
from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

MAX_LINES = 50


def provision_tool(func):
    """Log the call in the request and return the error as text so the model can recover."""
    @functools.wraps(func)
    def wrapper(self, **kwargs):
        started = time.monotonic()
        try:
            result = func(self, **kwargs)
        except UserError as e:
            result = {'error': str(e)}
        log = self.env.context.get('provision_ai_tool_log')
        if log is not None:
            log.append({'tool': func.__name__.replace('_ai_tool_', ''), 'params': kwargs, 'result': result,
                        'ms': int((time.monotonic() - started) * 1000)})
        return json.dumps(result, ensure_ascii=False, default=str)
    return wrapper


class HrProvisionAiTools(models.AbstractModel):
    _name = 'hr.provision.ai.tools'
    _description = 'Herramientas IA de la revisión de provisiones'

    # ------------------------------------------------------------------
    # Context
    # ------------------------------------------------------------------

    def _request(self):
        request = self.env['hr.provision.ai.request'].browse(self.env.context.get('provision_ai_request_id'))
        if not request.exists() or not request.review_id:
            raise UserError(_("Herramienta disponible solo dentro de una consulta de revisión de provisiones."))
        return request

    def _review(self):
        review = self._request().review_id
        review.check_access('read')
        return review

    def _pseudo(self):
        return self.env.context.get('provision_ai_pseudonymizer')

    def _label(self, employee):
        pseudo = self._pseudo()
        return pseudo.label(employee) if pseudo else employee.name

    def _line(self, line_id):
        review = self._review()
        line = self.env['hr.provision.review.line'].browse(int(line_id or 0)).exists()
        if not line or line.review_id != review:
            raise UserError(_("La línea %s no pertenece a esta revisión. Búsquela con find_lines.", line_id))
        return line

    @staticmethod
    def _money(value):
        return round(value or 0.0, 2)

    def _line_summary(self, line):
        return {
            'line_id': line.id,
            'employee': self._label(line.employee_id),
            'concept': line.concept_id.code,
            'model': line.provision_model,
            'department': line.department_id.name,
            'contract_type': line.contract_type_id.display_name,
            'wage': self._money(line.wage),
            'wage_type': line.wage_type,
            'date_start': line.date_start,
            'retired': line.retired,
            'opening_balance': self._money(line.opening_balance),
            'period_provision': self._money(line.period_provision),
            'payments': self._money(line.payments),
            'adjustments': self._money(line.adjustments),
            'closing_balance': self._money(line.closing_balance),
            'recomputed_obligation': self._money(line.recomputed_obligation),
            'diff_recomputed': self._money(line.diff_recomputed),
            'accounting_balance': self._money(line.accounting_balance),
            'diff_accounting': self._money(line.diff_accounting),
            'status': line.status,
            'informative': line.informative,
            'simulation_error': line.simulation_error or None,
        }

    # ------------------------------------------------------------------
    # Tools
    # ------------------------------------------------------------------

    @provision_tool
    def _ai_tool_get_review_summary(self):
        review = self._review()
        lines = review.line_ids.filtered(lambda l: not l.informative)
        top = lines.sorted(lambda l: abs(l.diff_recomputed) + abs(l.diff_accounting), reverse=True)[:10]
        issues = review.issue_ids.filtered(lambda i: i.state == 'open')
        variations = []
        for line in lines:
            monthly = line.get_monthly_provisions()
            months = sorted(monthly)
            for previous, current in zip(months, months[1:]):
                if monthly[previous]:
                    change = (monthly[current] - monthly[previous]) / abs(monthly[previous]) * 100
                    variations.append((abs(change), line, current, round(change, 1)))
        variations.sort(key=lambda v: v[0], reverse=True)
        return {
            'review': review.name,
            'company': review.company_id.name,
            'date_from': review.date_from,
            'date_to': review.date_to,
            'state': review.state,
            'provision_model': review.provision_model,
            'tolerance_amount': review.tolerance_amount,
            'tolerance_pct': review.tolerance_pct,
            'totals_by_concept': [{k: (self._money(v) if isinstance(v, float) else v) for k, v in t.items()}
                                  for t in review._concept_totals()],
            'open_issues_by_severity': {
                'error': review.issue_error_count, 'warning': review.issue_warning_count,
                'info': review.issue_info_count},
            'open_issues_by_rule': {code: len(issues.filtered(lambda i, c=code: i.rule_code == c))
                                    for code in sorted(set(issues.mapped('rule_code')))},
            'top_differences': [self._line_summary(line) for line in top],
            'top_monthly_variations': [{'line_id': line.id, 'employee': self._label(line.employee_id),
                                        'concept': line.concept_id.code, 'month': month, 'change_pct': pct}
                                       for __, line, month, pct in variations[:10]],
        }

    @provision_tool
    def _ai_tool_find_lines(self, employee=None, concept=None, department=None, status=None, only_differences=False,
                            limit=20):
        review = self._review()
        domain = [('review_id', '=', review.id)]
        if employee:
            pseudo = self._pseudo()
            if pseudo and pseudo.enabled and str(employee).upper().startswith('EMP-'):
                domain.append(('employee_id', '=', int(str(employee)[4:])))
            else:
                domain.append(('employee_id.name', 'ilike', employee))
        if concept:
            domain.append(('concept_code', '=', concept))
        if department:
            domain.append(('department_id.name', 'ilike', department))
        if status:
            domain.append(('status', '=', status))
        if only_differences:
            domain.append(('has_difference', '=', True))
        lines = self.env['hr.provision.review.line'].search(domain, limit=min(int(limit or 20), MAX_LINES))
        return {'count': len(lines), 'lines': [self._line_summary(line) for line in lines]}

    @provision_tool
    def _ai_tool_get_line_trace(self, line_id):
        line = self._line(line_id)
        pseudo = self._pseudo()
        steps = []
        for trace in line.trace_ids:
            steps.append({
                'step': trace.sequence,
                'type': trace.step_code,
                'label': trace.label,
                'formula': pseudo.hide(trace.formula) if pseudo else trace.formula,
                'values': json.loads(trace.inputs or '{}'),
                'result': self._money(trace.result),
                'source': trace.source_model,
                'legal_ref': trace.legal_ref,
            })
        return {'line': self._line_summary(line), 'trace': steps,
                'issues': [{'rule': i.rule_code, 'severity': i.severity, 'state': i.state, 'message':
                            pseudo.hide(i.message) if pseudo else i.message} for i in line.issue_ids]}

    @provision_tool
    def _ai_tool_get_movements(self, line_id):
        line = self._line(line_id)
        return {'line_id': line.id, 'opening_balance': self._money(line.opening_balance), 'movements': [{
            'date': move.date, 'period': move.period_name, 'kind': move.kind, 'code': move.code,
            'amount': self._money(move.amount), 'payslip_id': move.payslip_id.id,
        } for move in line.move_ids], 'closing_balance': self._money(line.closing_balance)}

    @provision_tool
    def _ai_tool_get_employee_events(self, line_id):
        line = self._line(line_id)
        contract = line.contract_id.sudo()
        review = line.review_id
        since = review.date_to - timedelta(days=365)
        wages = [{'date': w.date, 'wage': self._money(w.wage)}
                 for w in contract.wage_history_ids.sorted('date') if w.date and w.date >= since - timedelta(days=365)]
        leaves = self.env['hr.leave'].sudo().search([
            ('contract_id', '=', contract.id), ('state', 'not in', ('cancel', 'refuse', 'draft')),
            ('date_end', '>=', since), ('date_start', '<=', review.date_to)], limit=50) \
            if 'date_end' in self.env['hr.leave']._fields else self.env['hr.leave']
        return {
            'employee': self._label(line.employee_id),
            'date_start': contract.date_start,
            'settlement_date': contract.settlement_date,
            'contract_state': contract.state,
            'contract_type': contract.contract_type_id.display_name,
            'term': contract.term,
            'wage': self._money(contract.wage),
            'wage_type': line.wage_type,
            'fiscal_type': line.fiscal_type_code,
            'skip_transport_aid': contract.skip_commute_allowance,
            'wage_history': wages,
            'leaves': [{'type': leave.leave_type_id.name, 'category': leave.category_type,
                        'from': leave.date_start, 'to': leave.date_end,
                        'days': getattr(leave, 'number_of_days', None)} for leave in leaves],
            'vacation_days_pending': line.vacation_days_pending,
            'unpaid_leave_days_in_period': line.unpaid_leave_days_period,
        }

    @provision_tool
    def _ai_tool_get_accounting_balance(self, line_id):
        line = self._line(line_id)
        if not line.account_id:
            return {'line_id': line.id, 'error': _('El concepto de provisión no tiene cuenta para el tipo de contrato.')}
        amls = self.env['account.move.line'].sudo().search([
            ('account_id', '=', line.account_id.id), ('partner_id', '=', line.partner_id.id),
            ('parent_state', '=', 'posted'), ('date', '<=', line.review_id.date_to),
            ('company_id', '=', line.company_id.id)], order='date desc', limit=20)
        return {
            'line_id': line.id,
            'account': line.account_id.display_name,
            'partner': self._label(line.employee_id) if line.partner_id == line.employee_id.partner_id else
            line.partner_id.display_name,
            'balance': self._money(line.accounting_balance),
            'provisioned': self._money(line.accounting_balance - line.diff_accounting),
            'difference': self._money(line.diff_accounting),
            'shared_account': line.accounting_shared,
            'last_entries': [{'date': aml.date, 'move': aml.move_id.name, 'journal': aml.journal_id.code,
                              'debit': self._money(aml.debit), 'credit': self._money(aml.credit),
                              'from_payroll': bool(aml.move_id.ref and 'NOM' in (aml.move_id.ref or ''))}
                             for aml in amls],
        }

    @provision_tool
    def _ai_tool_simulate(self, line_id, date_to=None, wage=None):
        line = self._line(line_id)
        review = line.review_id
        sim_date = fields.Date.to_date(date_to) if date_to else review.date_to
        if line.retired:
            raise UserError(_("El contrato está liquidado: no se puede simular."))
        overrides = {'provision_sim_date': sim_date}
        if wage:
            overrides['provision_sim_wage'] = float(wage)
        results = review.with_context(**overrides)._simulate_settlement(line.contract_id)
        result = results.get(line.contract_id.id, {})
        codes = line.concept_id._get_settlement_codes()
        obligation = sum(result.get('totals', {}).get(code, 0.0) for code in codes)
        return {
            'line_id': line.id, 'date_to': sim_date, 'wage': wage or self._money(line.contract_id.wage),
            'concept': line.concept_id.code, 'obligation': self._money(obligation),
            'detail': {code: self._money(value) for code, value in result.get('totals', {}).items() if code in codes},
            'difference_vs_closing_balance': self._money(obligation - line.closing_balance),
            'error': result.get('error') or None,
            'note': _('Simulación sin guardar: no cambia la revisión ni la nómina.'),
        }

    @provision_tool
    def _ai_tool_get_rules(self):
        review = self._review()
        rules = self.env['hr.provision.rule']._get_rules_for_company(review.company_id)
        return {'rules': [{'code': r.code, 'name': r.name, 'severity': r.severity, 'threshold': r.threshold,
                           'concepts': r.concept_ids.mapped('code'), 'legal_ref': r.legal_ref,
                           'description': r.description} for r in rules],
                'tolerance_amount': review.tolerance_amount, 'tolerance_pct': review.tolerance_pct}
