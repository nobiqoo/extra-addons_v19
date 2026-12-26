# -*- coding: utf-8 -*-
"""
Deterministic validation rules of the provision review (PRV-001 … PRV-018).

Each builtin rule is a method ``_rule_prv_NNN(line, rule)`` that returns None when the
line is fine, or a dict with message, expected and actual values. Custom rules run
their Python code with safe_eval. Rules never depend on the AI.
"""
import json
import logging
from datetime import date

from odoo import _, models
from odoo.tools import float_round
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)

# Rules that compare against the accounting run once all the batches are done
# Evaluated after the accounting reconciliation, which they read
FINAL_RULES = {'PRV-002', 'PRV-003', 'PRV-019'}
TWO_PERIODS_OF_VACATION = 30.0


class HrProvisionReview(models.Model):
    _inherit = 'hr.provision.review'

    def _evaluate_rules(self, lines, final=False):
        """Run the active rules of the company on the lines and create the issues."""
        self.ensure_one()
        rules = self.env['hr.provision.rule']._get_rules_for_company(self.company_id)
        rules = rules.filtered(lambda r: (r.code in FINAL_RULES) == final)
        vals_list = []
        for rule in rules:
            method = getattr(self, '_rule_' + rule.code.lower().replace('-', '_'), None) if rule.builtin else None
            for line in lines:
                if rule.concept_ids and line.concept_id not in rule.concept_ids:
                    continue
                try:
                    found = method(line, rule) if method else self._eval_python_rule(line, rule)
                except Exception as e:  # noqa: BLE001 - a broken custom rule must not stop the review
                    _logger.warning("Provision rule %s failed on line %s: %s", rule.code, line.id, e)
                    found = {'message': _('La regla falló al evaluarse: %s', e), 'severity': 'warning'}
                if found:
                    vals_list.append(self._prepare_issue_vals(line, rule, found))
        self.env['hr.provision.review.issue'].with_context(provision_unlock=True).create(vals_list)
        lines.invalidate_recordset(['status'])

    def _prepare_issue_vals(self, line, rule, found):
        expected = found.get('expected')
        actual = found.get('actual')
        difference = found.get('difference')
        if difference is None and expected is not None and actual is not None:
            difference = float_round((expected or 0.0) - (actual or 0.0), 2)
        return {
            'review_id': self.id,
            'line_id': line.id,
            'rule_id': rule.id,
            'rule_code': rule.code,
            'lesson_id': rule.lesson_id.id,
            'severity': found.get('severity') or rule.severity,
            'message': found['message'],
            'expected_value': expected or 0.0,
            'actual_value': actual or 0.0,
            'difference': difference or 0.0,
            'legal_ref': rule.legal_ref or line.concept_id.legal_ref,
            'suggested_action': found.get('action') or rule.suggested_action,
            'origin': 'rule',
        }

    def _eval_python_rule(self, line, rule):
        context = {
            'line': line, 'review': self, 'rule': rule, 'tolerance': self.tolerance_amount,
            'abs': abs, 'round': round, 'min': min, 'max': max, 'result': False,
        }
        safe_eval(rule.sudo().python_code or '', context, mode='exec')
        result = context.get('result')
        if not result:
            return None
        if result is True:
            return {'message': rule.name}
        return dict(result, message=result.get('message') or rule.name)

    def _exceeds(self, difference, reference):
        """True when the difference is above both tolerances (amount and percentage)."""
        difference = abs(difference or 0.0)
        if difference <= (self.tolerance_amount or 0.0):
            return False
        if reference and self.tolerance_pct:
            return difference / abs(reference) * 100.0 > self.tolerance_pct
        return True

    # ------------------------------------------------------------------
    # Builtin rules
    # ------------------------------------------------------------------

    def _rule_prv_001(self, line, rule):
        if line.informative or line.closing_balance >= -(self.tolerance_amount or 0.0):
            return None
        return {'message': _('Saldo de provisión negativo: %s.', self._fmt(line.closing_balance)),
                'expected': 0.0, 'actual': line.closing_balance}

    def _rule_prv_002(self, line, rule):
        # Retired contracts are reported by PRV-005
        if line.informative or line.retired or not line.simulated:
            return None
        if not self._exceeds(line.diff_recomputed, line.recomputed_obligation or line.closing_balance):
            return None
        return {'message': _('El saldo provisionado (%(prov)s) difiere de la obligación recalculada (%(rec)s) en %(diff)s.',
                             prov=self._fmt(line.closing_balance), rec=self._fmt(line.recomputed_obligation),
                             diff=self._fmt(line.diff_recomputed)) + self._manual_entries_hint(line),
                'expected': line.recomputed_obligation, 'actual': line.closing_balance}

    def _rule_prv_003(self, line, rule):
        if line.informative or not line.accounting_group_leader:
            return None
        if not line.account_id:
            if abs(line.closing_balance) <= (self.tolerance_amount or 0.0):
                return None
            return {'message': _('El concepto de provisión no tiene cuenta contable para el tipo de contrato: '
                                 'no se puede conciliar.'), 'severity': 'warning'}
        if abs(line.diff_accounting) <= (self.tolerance_amount or 0.0):
            return None
        provisioned = line.accounting_balance - line.diff_accounting
        shared = _(' (cuenta compartida por varios conceptos)') if line.accounting_shared else ''
        return {'message': _('Saldo contable %(acc)s de %(account)s / %(partner)s distinto al provisionado '
                             '%(prov)s%(shared)s: diferencia %(diff)s (cesantías, intereses y prima: del año o '
                             'semestre del corte).',
                             acc=self._fmt(line.accounting_balance), account=line.account_id.code,
                             partner=line.partner_id.display_name, prov=self._fmt(provisioned), shared=shared,
                             diff=self._fmt(line.diff_accounting)) + self._manual_entries_hint(line),
                'expected': provisioned, 'actual': line.accounting_balance,
                'difference': line.diff_accounting}

    def _rule_prv_004(self, line, rule):
        if line.informative or line.retired or not line.concept_id.provision_code:
            return None
        if line.wage_type == 'integral' and not line.concept_id.applies_to_integral:
            return None
        if line.fiscal_type_code in ('12', '23'):
            return None
        contract = line.contract_id
        start = max(contract.date_start, self.date_from)
        if (self.date_to - start).days < 28:
            return None
        if line.period_provision or line.adjustments or line.move_ids.filtered(lambda m: m.kind in ('provision', 'adjustment')):
            return None
        return {'message': _('Empleado activo sin provisión de %s en el periodo.', line.concept_id.name),
                'expected': line.recomputed_obligation, 'actual': 0.0}

    def _rule_prv_005(self, line, rule):
        if line.informative or not line.retired:
            return None
        if abs(line.closing_balance) <= (self.tolerance_amount or 0.0):
            return None
        return {'message': _('Contrato liquidado el %(date)s con saldo de provisión sin descargar: %(bal)s.',
                             date=line.contract_id.settlement_date, bal=self._fmt(line.closing_balance)),
                'expected': 0.0, 'actual': line.closing_balance}

    def _rule_prv_006(self, line, rule):
        if line.wage_type != 'integral' or line.concept_id.applies_to_integral or line.informative:
            return None
        amount = line.period_provision + line.adjustments
        if not amount and abs(line.closing_balance) <= (self.tolerance_amount or 0.0):
            return None
        return {'message': _('Salario integral con provisión de %s: el salario integral no la causa.',
                             line.concept_id.name),
                'expected': 0.0, 'actual': amount or line.closing_balance}

    def _rule_prv_007(self, line, rule):
        if line.informative or line.fiscal_type_code not in ('12', '23'):
            return None
        amount = line.period_provision + line.adjustments
        if not amount:
            return None
        return {'message': _('El tipo de cotizante %(code)s (aprendiz en etapa lectiva o estudiante) no causa '
                             'prestaciones y tiene provisión de %(amount)s.',
                             code=line.fiscal_type_code, amount=self._fmt(amount)),
                'expected': 0.0, 'actual': amount}

    def _rule_prv_008(self, line, rule):
        if line.concept_id.code != 'cesantias' or line.provision_model != 'percentage' or not line.salary_changed:
            return None
        if not line.simulated or not self._exceeds(line.diff_recomputed, line.recomputed_obligation):
            return None
        return {'message': _('Cambio de salario en el periodo sin ajuste retroactivo de cesantías: falta '
                             'provisionar %s.', self._fmt(line.diff_recomputed)),
                'expected': line.recomputed_obligation, 'actual': line.closing_balance}

    def _rule_prv_009(self, line, rule):
        if not line.simulated or line.informative or line.wage_type != 'ordinario':
            return None
        smmlv = self._get_smmlv()
        concept = line.concept_id
        if concept.includes_transport_aid:
            if not smmlv or line.wage > 2 * smmlv or line.contract_id.skip_commute_allowance:
                return None
            if line.transport_aid_included:
                return None
            return {'message': _('Salario hasta 2 SMMLV sin auxilio de transporte en la base de %s.', concept.name)}
        if concept.code == 'vacaciones' and line.transport_aid_included:
            return {'message': _('La base de vacaciones incluye auxilio de transporte (%s).',
                                 self._fmt(line.transport_aid_amount)),
                    'expected': 0.0, 'actual': line.transport_aid_amount}
        return None

    def _rule_prv_010(self, line, rule):
        if line.concept_id.code != 'vacaciones' or not line.simulated or not line.overtime_last_year:
            return None
        if line.variable_avg <= (self.tolerance_amount or 0.0):
            return None
        return {'message': _('Horas extras o recargos pagados en el último año (%(ot)s) y la base de vacaciones '
                             'trae un componente variable de %(var)s: verifique que no se incluyó trabajo '
                             'suplementario.', ot=self._fmt(line.overtime_last_year), var=self._fmt(line.variable_avg)),
                'expected': 0.0, 'actual': line.variable_avg}

    def _rule_prv_011(self, line, rule):
        if line.informative or not line.simulated or not line.unpaid_leave_days_period:
            return None
        if line.concept_id.code not in ('cesantias', 'prima', 'vacaciones'):
            return None
        if line.days_unpaid >= line.unpaid_leave_days_period:
            return None
        return {'message': _('%(leave)s días de licencia no remunerada o suspensión en el periodo y la '
                             'liquidación descuenta %(disc)s.', leave=line.unpaid_leave_days_period,
                             disc=line.days_unpaid),
                'expected': line.unpaid_leave_days_period, 'actual': line.days_unpaid}

    def _rule_prv_012(self, line, rule):
        # Interests grow every month by nature: they accrue on a balance that keeps growing
        if line.informative or line.concept_id.code == 'intereses':
            return None
        monthly = json.loads(line.monthly_provisions or '{}')
        months = sorted(monthly)
        threshold = rule.threshold or 30.0
        events = line.salary_changed or line.unpaid_leave_days_period or line.payments
        if events:
            return None
        for previous, current in zip(months, months[1:]):
            before, after = monthly[previous], monthly[current]
            if not before or abs(after - before) <= (self.tolerance_amount or 0.0):
                continue
            change = (after - before) / abs(before) * 100.0
            if abs(change) > threshold:
                return {'message': _('La provisión de %(month)s varió %(pct)s %% frente a %(prev)s sin una novedad '
                                     'que lo sustente.', month=current, pct=round(change, 1), prev=previous),
                        'expected': before, 'actual': after}
        return None

    def _rule_prv_013(self, line, rule):
        if line.informative or not line.payments or not (line.simulated or line.retired):
            return None
        excess = line.closing_balance - line.recomputed_obligation
        if excess <= (self.tolerance_amount or 0.0):
            return None
        margin = max(self.tolerance_amount or 0.0, 0.05 * line.payments)
        if abs(excess - line.payments) > margin:
            return None
        return {'message': _('Pagos por %(pay)s en el periodo que no descargaron el acumulado: el saldo excede la '
                             'obligación en %(exc)s.', pay=self._fmt(line.payments), exc=self._fmt(excess)),
                'expected': line.recomputed_obligation, 'actual': line.closing_balance}

    def _rule_prv_014(self, line, rule):
        if line.concept_id.code != 'cesantias':
            return None
        consigned = line.move_ids.filtered(lambda m: m.kind == 'payment' and m.code in ('CES', 'CESLY'))
        if not consigned:
            return None
        year = consigned[0].date.year - 1
        balance_dec = self._balance_at(line, date(year, 12, 31))
        paid = -sum(consigned.mapped('amount'))
        if balance_dec is None or abs(paid - balance_dec) <= (self.tolerance_amount or 0.0):
            return None
        return {'message': _('Cesantías consignadas (%(paid)s) distintas al saldo al 31 de diciembre de %(year)s '
                             '(%(bal)s).', paid=self._fmt(paid), year=year, bal=self._fmt(balance_dec)),
                'expected': balance_dec, 'actual': paid}

    def _rule_prv_015(self, line, rule):
        if line.concept_id.code != 'intereses' or line.informative:
            return None
        for year in range(self.date_from.year, self.date_to.year + 1):
            deadline = date(year, 1, 31)
            if not (self.date_from <= deadline <= self.date_to):
                continue
            balance_dec = self._balance_at(line, date(year - 1, 12, 31))
            paid = line.move_ids.filtered(lambda m, y=year: m.kind == 'payment' and m.date.year == y and m.date.month == 1)
            if balance_dec and balance_dec > (self.tolerance_amount or 0.0) and not paid:
                return {'message': _('Intereses sobre cesantías de %(year)s (%(bal)s) sin pagar al 31 de enero.',
                                     year=year - 1, bal=self._fmt(balance_dec)),
                        'expected': balance_dec, 'actual': 0.0}
        return None

    def _rule_prv_016(self, line, rule):
        if line.concept_id.code != 'vacaciones' or line.retired:
            return None
        limit = rule.threshold or TWO_PERIODS_OF_VACATION
        days = line.vacation_days_pending
        if days < 0:
            return {'message': _('Días de vacaciones pendientes negativos: %s.', days), 'expected': 0.0, 'actual': days}
        if days > limit:
            return {'message': _('%(days)s días de vacaciones pendientes: más de dos periodos acumulados.', days=days),
                    'expected': limit, 'actual': days}
        return None

    def _rule_prv_017(self, line, rule):
        contract = line.contract_id
        missing = []
        if not contract.date_start:
            missing.append(_('fecha de ingreso'))
        if not contract.wage:
            missing.append(_('salario'))
        if not contract.contract_type_id:
            missing.append(_('tipo de contrato'))
        if not missing or line.concept_id != self.concept_ids.sorted('sequence')[:1]:
            return None
        return {'message': _('Contrato sin %s.', ', '.join(missing))}

    def _rule_prv_018(self, line, rule):
        if line.concept_id.code != 'indemnizacion':
            return None
        if line.contract_id.term not in ('fijo', 'indefinido', 'obra-labor'):
            return {'message': _('Indemnización activa para un tipo de contrato sin regla configurada (%s).',
                                 line.contract_id.contract_type_id.display_name or '-')}
        if line.simulation_error:
            return {'message': _('No se pudo calcular la indemnización: %s', line.simulation_error)}
        return None

    def _rule_prv_019(self, line, rule):
        if line.informative or not line.accounting_group_leader or not line.account_id:
            return None
        start = self._cycle_start(line.concept_id, self.date_to)
        if not start or abs(line.accounting_prior_balance) <= (self.tolerance_amount or 0.0):
            return None
        pending = sum(self._previous_cycle_pending(l) for l in self.line_ids.filtered(
            lambda l: l.account_id == line.account_id and l.partner_id == line.partner_id))
        return {'message': _('La cuenta %(account)s de %(partner)s tiene %(prior)s de periodos anteriores al %(start)s '
                             'sin pagar (la nómina tiene pendiente de ese periodo %(pending)s).',
                             account=line.account_id.code, partner=line.partner_id.display_name,
                             prior=self._fmt(line.accounting_prior_balance), start=start,
                             pending=self._fmt(pending)),
                'expected': pending, 'actual': line.accounting_prior_balance}

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _manual_entries_hint(self, line):
        """Probable cause of a difference: entries of the account that do not come from payroll."""
        group = self.line_ids.filtered(lambda l: l.account_id == line.account_id and l.partner_id == line.partner_id
                                       and l.manual_entries) if line.account_id else line
        entries = (group[:1] or line).manual_entries
        if not entries:
            return ''
        amount = (group[:1] or line).manual_entries_amount
        return ' ' + _('Posible causa: asientos manuales (que no vienen de nómina) en la cuenta por un neto de '
                       '%(amount)s: %(entries)s.', amount=self._fmt(amount), entries=entries)

    def _get_smmlv(self):
        variables = self.env['economic.variable'].sudo().with_company(self.company_id)
        try:
            return variables.get_value_by_date('SMMLV', self.date_to) or 0.0
        except Exception:  # noqa: BLE001 - missing yearly value
            return 0.0

    def _balance_at(self, line, cutoff):
        """Provision ledger of the line at a date (from the period movements or the history)."""
        # The line holds the movements from the start of its cycle (vacations: of the review)
        if cutoff < (self._cycle_start(line.concept_id, self.date_to) or self.date_from):
            rows = self._fetch_movements(line.contract_id, None, cutoff)
            rows = [r for r in rows if r['concept'] == line.concept_id]
            if not rows:
                return None
            opening, period = self._split_ledger(line.concept_id, rows, cutoff)
            return opening + sum(r['signed'] for r in period)
        moves = line.move_ids.filtered(lambda m: m.date <= cutoff)
        return line.opening_balance + sum(moves.mapped('amount'))
