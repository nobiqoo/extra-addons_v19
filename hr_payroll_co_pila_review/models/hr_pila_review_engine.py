# -*- coding: utf-8 -*-
"""Capa Odoo: arma el dataset desde hr_payroll_co, ejecuta el motor y guarda hallazgos."""
import json
import logging
from datetime import timedelta

from odoo import api, fields, models, _
from odoo.exceptions import UserError

from ..lib.pila_rules import run_review, NORMS

_logger = logging.getLogger(__name__)

SALARY_CATEGORIES = ('earnings', 'o_salarial_earnings', 'comp_earnings', 'o_rights')
EXCLUDED_CODES = ('PRIMA', 'PRIMA_LIQ', 'VAC_LIQ')
DEDUCTION_CODES = ('DED_PENS', 'DED_EPS', 'FOND_SOL', 'FOND_SUB', 'DED_PENS_PUBLIC', 'DED_PENS_ACCAI')
POLICIES = (
    'hr_payroll_co.eps_rate_employee', 'hr_payroll_co.eps_rate_employer',
    'hr_payroll_co.pen_rate_employee', 'hr_payroll_co.pen_rate_employer',
    'hr_payroll_co.pay_ccf_mat_pat', 'hr_payroll_co.apply_parafiscal_pila',
    'hr_payroll_co.full_quote_february_pila', 'hr_payroll_co.pay_ccf_leave_pay',
    'hr_payroll_co.dont_apply_labor_reform', 'hr_payroll_co.pay_advance_vacation',
    'hr_payroll_co.pila_with_previous_ibc', 'hr_payroll_co.take_net_salary_in_pila',
    'hr_payroll_co.assumed_disability_february', 'hr_payroll_co.pays_eg_general_complement',
)
LINE_FIELDS = [
    'ing', 'ret', 'tde', 'tae', 'tdp', 'tap', 'vsp', 'fixes', 'vst', 'sln', 'ige', 'lma', 'vac_lr', 'avp', 'vct', 'irl',
    'afp_code', 'afp_to_code', 'eps_code', 'eps_to_code', 'ccf_code',
    'pens_days', 'eps_days', 'arl_days', 'ccf_days', 'w_hours', 'global_ibc', 'wage', 'wage_type',
    'pens_ibc', 'eps_ibc', 'arl_ibc', 'ccf_ibc', 'other_ibc',
    'pens_rate', 'pens_cot', 'ap_vol_contributor', 'ap_vol_company', 'pens_total', 'fsol', 'fsub', 'ret_cont_vol',
    'pens_public', 'pens_accai', 'eps_rate', 'eps_cot', 'ups', 'gd_amount', 'mat_amount',
    'work_center', 'fiscal_code', 'arl_rate', 'arl_cot', 'ccf_rate', 'ccf_cot', 'arl_code', 'arl_risk',
    'sena_rate', 'sena_cot', 'icbf_rate', 'icbf_cot', 'esap_rate', 'esap_cot', 'men_rate', 'men_cot', 'exonerated',
    'k_start', 'k_end', 'vsp_start', 'sln_start', 'sln_end', 'ige_start', 'ige_end', 'lma_start', 'lma_end',
    'vac_start', 'vac_end', 'vct_start', 'vct_end', 'atep_start', 'atep_end',
]


def _param_bool(value):
    return value not in (False, None, '', 'False', '0')


class HrPilaReviewEngine(models.AbstractModel):
    _name = 'hr.pila.review.engine'
    _description = 'Motor de revisión de PILA'

    # ------------------------------------------------------------------ #
    # Parámetros
    # ------------------------------------------------------------------ #
    def _get_settings(self):
        icp = self.env['ir.config_parameter'].sudo()
        return {
            'tolerance_ibc': float(icp.get_param('hr_pila_review.tolerance_ibc') or 1000),
            'tolerance_cot': float(icp.get_param('hr_pila_review.tolerance_cot') or 1000),
            'variation_threshold': float(icp.get_param('hr_pila_review.variation_threshold') or 10) / 100.0,
        }

    def _get_params(self, form):
        period = form.period_id
        icp = self.env['ir.config_parameter'].sudo()
        policies = {}
        for key in POLICIES:
            val = icp.get_param(key)
            policies[key] = float(val or 0) if 'rate' in key else _param_bool(val)
        econ = self.env['economic.variable'].with_company(form.company_id)
        smmlv = econ.get_value_by_date('SMMLV', period.start)
        try:
            fsol = econ.get_value_by_date('FSOL', period.start)
            fsub = econ.get_value_by_date('FSUB', period.start)
        except Exception:  # noqa: BLE001 - variable no configurada
            fsol = fsub = None
        concept = self.env['hr.concept']
        try:
            labor_reform = concept._apply_labor_reform({'period': period, 'politics': policies})
        except Exception:  # noqa: BLE001
            labor_reform = False
        try:
            pension_reform = concept._apply_pension_reform({'period': period})
        except Exception:  # noqa: BLE001
            pension_reform = False
        norm_values, _used = self.env['hr.pila.parameter'].get_values(period.end, form.company_id)
        params = {
            'smmlv': float(smmlv),
            'pen_rate_employee': policies['hr_payroll_co.pen_rate_employee'] or 4.0,
            'pen_rate_employer': policies['hr_payroll_co.pen_rate_employer'] or 12.0,
            'eps_rate_employee': policies['hr_payroll_co.eps_rate_employee'] or 4.0,
            'eps_rate_employer': policies['hr_payroll_co.eps_rate_employer'] or 8.5,
            'apply_parafiscal_pila': policies['hr_payroll_co.apply_parafiscal_pila'],
            'take_net_salary_in_pila': policies['hr_payroll_co.take_net_salary_in_pila'],
            'labor_reform': bool(labor_reform),
            'pension_reform': bool(pension_reform),
            'fsp_table_fsol': fsol if isinstance(fsol, list) else None,
            'fsp_table_fsub': fsub if isinstance(fsub, list) else None,
            'policies': policies,
            # Base normativa versionada (hr.pila.parameter)
            'arl_table': norm_values.get('ARL_TABLE'),
            'fsp_table': norm_values.get('FSP_TABLE'),
            'ibc_max_smmlv': norm_values.get('IBC_MAX_SMMLV', 25),
            'exo_limit_smmlv': norm_values.get('EXO_LIMIT_SMMLV', 10),
            'integral_min_smmlv': norm_values.get('INTEGRAL_MIN_SMMLV', 13),
            'integral_factor': norm_values.get('INTEGRAL_FACTOR', 0.7),
            'non_salary_limit': norm_values.get('NON_SALARY_LIMIT', 0.4),
            'high_risk_extra': norm_values.get('HIGH_RISK_EXTRA', 0.10),
            'ccf_rate': norm_values.get('CCF_RATE', 0.04),
            'sena_rate': norm_values.get('SENA_RATE', 0.02),
            'icbf_rate': norm_values.get('ICBF_RATE', 0.03),
            'hours_month': norm_values.get('HOURS_MONTH', 220),
        }
        params.update(self._get_settings())
        return params

    # ------------------------------------------------------------------ #
    # Dataset
    # ------------------------------------------------------------------ #
    def build_dataset(self, form):
        form.ensure_one()
        if not form.period_id:
            raise UserError(_('La planilla no tiene periodo.'))
        cr = self.env.cr
        period = form.period_id
        start, end = period.start, period.end
        params = self._get_params(form)
        smmlv = params['smmlv']
        lines_rs = form.contribution_line_ids
        contracts_rs = form.contracts_ids | lines_rs.mapped('contract_id')
        cids = tuple(contracts_rs.ids) or (0,)

        # ---------------- Conceptos de nómina del periodo ---------------- #
        cr.execute("""
            SELECT HP.contract_id, HP.name, HP.state, HC.code, COALESCE(HC.name, HPL.name), HPL.category,
                   (HPL.leave_id IS NOT NULL) AS is_leave, SUM(HPL.qty), SUM(HPL.total)
            FROM hr_payslip_line HPL
            JOIN hr_payslip HP ON HP.id = HPL.payslip_id
            JOIN hr_period PP ON PP.id = HP.period_id
            LEFT JOIN hr_concept HC ON HC.id = HPL.concept_id
            WHERE HP.contract_id IN %(cids)s AND PP.start <= %(end)s AND PP.end >= %(start)s
              AND HPL.total IS NOT NULL
            GROUP BY HP.contract_id, HP.name, HP.state, HC.code, COALESCE(HC.name, HPL.name), HPL.category, is_leave
        """, {'cids': cids, 'start': start, 'end': end})
        concept_rows = cr.fetchall()
        payroll = {cid: dict(has_payslip=False, salarial=0.0, non_salarial=0.0, leave_amount=0.0, vac_money=0.0,
                             vac_paid=0.0, variable=0.0, deductions={}, vst_novelty=False) for cid in contracts_rs.ids}
        concepts = {cid: [] for cid in contracts_rs.ids}
        for cid, slip, state, code, name, cat, is_leave, qty, total in concept_rows:
            if isinstance(name, dict):
                name = name.get(self.env.lang) or name.get('es_CO') or next(iter(name.values()), '')
            p = payroll.setdefault(cid, dict(has_payslip=False, salarial=0.0, non_salarial=0.0, leave_amount=0.0,
                                             vac_money=0.0, vac_paid=0.0, variable=0.0, deductions={}, vst_novelty=False))
            p['has_payslip'] = True
            if state != 'paid':
                p['has_unpaid'] = True
            total = total or 0.0
            concepts.setdefault(cid, []).append(dict(payslip=slip, payslip_state=state, code=code, name=name, category=cat,
                                                     leave=is_leave, qty=qty, total=total))
            if cat in SALARY_CATEGORIES and code not in EXCLUDED_CODES and not is_leave:
                p['salarial'] += total
                if code != 'BASICO' and cat in ('earnings', 'comp_earnings', 'o_salarial_earnings') and state == 'paid':
                    p['variable'] += total
            if cat == 'o_earnings' and state == 'paid':
                p['non_salarial'] += total
            if code == 'VAC_LIQ':
                p['vac_money'] += total
            if code in DEDUCTION_CODES and state == 'paid':
                p['deductions'][code] = p['deductions'].get(code, 0.0) + total

        # ---------------- Ausencias del periodo ---------------- #
        cr.execute("""
            SELECT HL.id, HL.name, HLT.category_type, HLT.name, HL.date_start, HL.date_end, HL.number_order_eps,
                   HL.contract_id, MIN(HLL.date), MAX(HLL.date),
                   COUNT(*) FILTER (WHERE EXTRACT(DAY FROM HLL.date) != 31),
                   COALESCE(SUM(HLL.amount), 0)
            FROM hr_leave_line HLL
            JOIN hr_leave HL ON HL.id = HLL.leave_id
            JOIN hr_leave_type HLT ON HLT.id = HL.leave_type_id
            WHERE HL.contract_id IN %(cids)s AND HLL.date BETWEEN %(start)s AND %(end)s
            GROUP BY HL.id, HL.name, HLT.category_type, HLT.name, HL.date_start, HL.date_end, HL.number_order_eps, HL.contract_id
        """, {'cids': cids, 'start': start, 'end': end})
        leaves = {cid: [] for cid in contracts_rs.ids}
        Contract = self.env['hr.contract']
        for lid, lname, cat, tname, dstart, dend, auth, cid, pmin, pmax, days, amount in cr.fetchall():
            if isinstance(tname, dict):
                tname = tname.get(self.env.lang) or next(iter(tname.values()), '')
            lv = dict(id=lid, name=lname or str(lid), category=cat, type_name=tname, date_start=dstart, date_end=dend,
                      auth=auth, start_in_period=pmin, end_in_period=pmax, days_in_period=days, amount_in_period=amount)
            if cat in ('VAC', 'PAY') and dstart:
                try:
                    lv['ibc_previous'] = Contract.browse(cid).get_ibc_previous(dstart, smmlv, exclude_vac_money=True)
                except Exception:  # noqa: BLE001
                    _logger.debug('No se pudo calcular IBC previo de la ausencia %s', lid)
            leaves.setdefault(cid, []).append(lv)
            p = payroll.get(cid)
            if p is not None:
                if cat == 'VAC_MONEY':
                    p['vac_money'] += amount
                else:
                    p['leave_amount'] += amount
                if cat == 'VAC':
                    p['vac_paid'] += amount

        # Novedades que sustentan VST (misma consulta de hr_payroll_co)
        for cid in contracts_rs.ids:
            tmp = {}
            try:
                self.env['hr.concept']._get_novelties_vst(cr, tmp, period, cid)
                payroll[cid]['vst_novelty'] = sum(tmp.values()) > 0
            except Exception:  # noqa: BLE001
                pass

        # ---------------- Historial salarial ---------------- #
        cr.execute("""SELECT contract_id, date, wage FROM wage_update_history
                      WHERE contract_id IN %(cids)s ORDER BY date""", {'cids': cids})
        wage_hist = {}
        for cid, d, w in cr.fetchall():
            wage_hist.setdefault(cid, []).append((d, w))

        # ---------------- Planilla anterior ---------------- #
        prev_end = start - timedelta(days=1)
        prev_lines = self.env['hr.contribution.form.line'].search([
            ('contribution_id.state', '=', 'paid'),
            ('contribution_id.company_id', '=', form.company_id.id),
            ('contribution_id.period_id.start', '<=', prev_end),
            ('contribution_id.period_id.end', '>=', prev_end),
            ('contract_id', 'in', contracts_rs.ids),
        ])
        previous = {}
        for pl in prev_lines:
            d = previous.setdefault(pl.contract_id.id, dict(form=pl.contribution_id.name, ibc=0.0, days=0, wage=0.0))
            d['ibc'] += pl.eps_ibc
            d['days'] += pl.eps_days
            if pl.main:
                d['wage'] = pl.wage
        has_previous_form = bool(self.env['hr.contribution.form'].search_count([
            ('company_id', '=', form.company_id.id), ('state', '=', 'paid'),
            ('period_id.start', '<=', prev_end), ('period_id.end', '>=', prev_end)]))

        # ---------------- Contratos ---------------- #
        contracts = {}
        for c in contracts_rs:
            try:
                wage = c.get_wage(end)['wage']
            except Exception:  # noqa: BLE001
                wage = c.wage
            partner = c.employee_id.partner_id
            contracts[c.id] = dict(
                id=c.id, name=c.name, employee=c.employee_id.name, employee_id=c.employee_id.id,
                doc=partner.vat or '', wage_period_end=wage,
                type_class=c.contract_type_id.type_class, fiscal_type=c.fiscal_type_id.code,
                fiscal_subtype=c.fiscal_subtype_id.code or '00', risk_name=c.risk_id.name,
                risk_pct=c.risk_id.risk_percentage, high_risk=getattr(c, 'high_risk', False),
                date_start=c.date_start, settlement_date=c.settlement_date,
                apprentice_to_worker_date=c.apprentice_to_worker_date,
                afp_name=c.afp_pension_id.name, eps_name=c.eps_id.name, ccf_name=c.ccf_id.name, arl_name=c.arl_id.name,
                wage_changes=wage_hist.get(c.id, []),
                payroll=payroll.get(c.id, {}), concepts=concepts.get(c.id, []),
                leaves=leaves.get(c.id, []), leaves_by_id={lv['id']: lv for lv in leaves.get(c.id, [])},
                previous=previous.get(c.id, {}), in_form=c in form.contracts_ids,
            )

        # ---------------- Líneas ---------------- #
        lines = []
        for rec in lines_rs.read(LINE_FIELDS):
            line = lines_rs.browse(rec['id'])
            rec['contract_id'] = line.contract_id.id
            rec['main'] = line.main
            rec['leave_id'] = line.leave_id.id or None
            rec['leave_category'] = line.leave_id.leave_type_id.category_type or None
            lines.append(rec)

        # ---------------- Controles de planilla ---------------- #
        cr.execute("""
            SELECT HP.contract_id, HC.name, E.name, SUM(HPL.total)
            FROM hr_payslip HP
            JOIN hr_period PP ON PP.id = HP.period_id
            JOIN hr_contract HC ON HC.id = HP.contract_id
            LEFT JOIN hr_employee E ON E.id = HC.employee_id
            LEFT JOIN hr_payslip_line HPL ON HPL.payslip_id = HP.id AND HPL.category IN %(cats)s
            WHERE HP.state = 'paid' AND HP.company_id = %(company)s
              AND PP.start <= %(end)s AND PP.end >= %(start)s
              AND HP.contract_id NOT IN (
                    SELECT REL.hr_contract_id FROM hr_contribution_form_hr_contract_rel REL
                    JOIN hr_contribution_form F ON F.id = REL.hr_contribution_form_id
                    WHERE F.period_id = %(period)s)
              AND HP.contract_id NOT IN (
                    SELECT L.contract_id FROM hr_contribution_form_line L
                    JOIN hr_contribution_form F ON F.id = L.contribution_id
                    WHERE F.period_id = %(period)s)
            GROUP BY HP.contract_id, HC.name, E.name
        """, {'cats': SALARY_CATEGORIES + ('o_earnings',), 'company': form.company_id.id,
              'start': start, 'end': end, 'period': period.id})
        omitted = []
        for cid, cname, ename, amount in cr.fetchall():
            if form.contract_group_id and Contract.browse(cid).contract_group_id != form.contract_group_id:
                continue
            omitted.append(dict(contract_id=cid, name=cname, employee=ename, amount=amount or 0.0))
            if cid not in contracts:
                c = Contract.browse(cid)
                contracts[cid] = dict(id=cid, name=c.name, employee=c.employee_id.name, employee_id=c.employee_id.id,
                                      doc=c.employee_id.partner_id.vat or '', in_form=False, payroll={}, concepts=[], leaves=[])

        slips = self.env['hr.payslip'].search([
            ('contract_id', 'in', contracts_rs.ids), ('period_id.start', '<=', end), ('period_id.end', '>=', start)])
        state_labels = dict(slips._fields['state']._description_selection(self.env)) if slips else {}
        unpaid = [dict(contract_id=s.contract_id.id, name=s.name, employee=s.employee_id.name or s.contract_id.employee_id.name,
                       state=state_labels.get(s.state, s.state)) for s in slips if s.state != 'paid']
        computed_at = min(lines_rs.mapped('create_date')) if lines_rs else None
        modified = []
        if computed_at:
            for s in slips.filtered(lambda s: s.write_date and s.write_date > computed_at):
                modified.append(dict(contract_id=s.contract_id.id, name=s.name, employee=s.employee_id.name,
                                     write_date=fields.Datetime.to_string(s.write_date),
                                     computed_at=fields.Datetime.to_string(computed_at)))

        # ---------------- Base normativa vigente ---------------- #
        norms_rs = self.env['hr.pila.norm'].get_vigentes(start, end, form.company_id)
        norms = {n.code: n.citation() for n in norms_rs}
        rules_config, unsupported = self.env['hr.pila.review.rule'].get_config(start, end, form.company_id)

        state_sel = dict(form._fields['state']._description_selection(self.env))
        return dict(
            form=dict(id=form.id, name=form.name, company=form.company_id.name,
                      nit=form.company_id.partner_id.vat or '', period=period.name or '%s' % start,
                      start=start, end=end, state=form.state, state_label=state_sel.get(form.state),
                      branch=form.branch_code, group=form.contract_group_id.name),
            params=params, contracts=contracts, lines=lines, omitted_contracts=omitted,
            unpaid_payslips=unpaid, modified_after=modified, has_previous_form=has_previous_form,
            norms=norms or NORMS, rules_config=rules_config, unsupported_rules=[r.code for r in unsupported],
            generated_at=fields.Datetime.to_string(fields.Datetime.context_timestamp(self, fields.Datetime.now())),
            user=self.env.user.name,
        )

    # ------------------------------------------------------------------ #
    # Revisión
    # ------------------------------------------------------------------ #
    def run(self, form):
        ds = self.build_dataset(form)
        findings, calc = run_review(ds, ds['rules_config'])
        self._save_findings(form, ds, findings)
        return ds, findings, calc

    @staticmethod
    def _line_key(line):
        """Identifica la línea de forma estable entre recálculos (las líneas se borran y se crean de nuevo)."""
        if not line:
            return False
        if line.main:
            return 'main'
        return 'leave:%s' % line.leave_id.id if line.leave_id else 'line'

    def _save_findings(self, form, ds, findings, source='rule'):
        # sudo: el empleado de nómina gestiona hallazgos pero no los crea ni los borra a mano
        Finding = self.env['hr.pila.review.finding'].sudo()
        Lesson = self.env['hr.pila.review.lesson']
        # Se conservan los hallazgos resueltos (soporte de auditoría); se reemplazan los abiertos del mismo origen
        Finding.search([('contribution_id', '=', form.id), ('source', '=', source), ('state', '=', 'open')]).unlink()
        resolved = Finding.search([('contribution_id', '=', form.id), ('source', '=', source), ('state', '!=', 'open')])
        resolved_keys = {(f.rule_code, f.line_key or False, f.contract_id.id or False, f.field_name or False) for f in resolved}
        rules = {r.code: r for r in self.env['hr.pila.review.rule'].sudo().search([])}
        norms = {n.code: n for n in self.env['hr.pila.norm'].sudo().search([])}
        exceptions = Lesson.get_exceptions(form.company_id, form.period_id.end)
        lines = {l.id: l for l in form.contribution_line_ids}
        vals_list, seen = [], set()
        for fd in findings:
            line = lines.get(fd.get('line_id'))
            line_key = self._line_key(line)
            key = (fd.get('rule_code'), line_key, fd.get('contract_id') or False, fd.get('field_name') or False)
            if key in resolved_keys or (source == 'ai' and key in seen):
                continue
            seen.add(key)
            norm_recs = [norms[c].id for c in fd.get('norm_codes') or [] if c in norms]
            vals = {
                'contribution_id': form.id,
                'line_id': line.id if line else False,
                'line_key': line_key,
                'contract_id': fd.get('contract_id') or False,
                'rule_id': rules[fd['rule_code']].id if fd.get('rule_code') in rules else False,
                'rule_code': fd.get('rule_code'),
                'source': fd.get('source') or source,
                'severity': fd['severity'],
                'title': fd['title'],
                'message': fd.get('message'),
                'suggestion': fd.get('suggestion'),
                'norm_text': fd.get('norm'),
                'norm_ids': [(6, 0, norm_recs)],
                'norm_validated': fd.get('norm_validated', True),
                'field_name': fd.get('field_name'),
                'current_value': self._fmt(fd.get('current_value'), fd.get('field_name')),
                'expected_value': self._fmt(fd.get('expected_value'), fd.get('field_name')),
                'difference': fd.get('difference') or 0.0,
                'apply_field': fd.get('apply_field'),
                'apply_value': json.dumps(fd.get('apply_value')) if fd.get('apply_field') else False,
                'confidence': fd.get('confidence') or 0.0,
            }
            # Aprendizajes: una excepción aprobada para esta regla y este contrato
            lesson = Lesson.match_exception(exceptions, fd.get('rule_code'), fd.get('contract_id'), fd.get('field_name'))
            if lesson:
                vals['lesson_id'] = lesson.id
                if lesson.auto_dismiss:
                    vals.update(state='dismissed', resolved_date=fields.Datetime.now(),
                                resolution_note=_('Descartado automáticamente por el aprendizaje "%(name)s": %(note)s',
                                                  name=lesson.name, note=lesson.note))
                else:
                    vals['message'] = (vals['message'] or '') + '\n' + _(
                        'Antecedente aprobado (%(times)s vez/veces): %(note)s', times=lesson.times, note=lesson.note)
            vals_list.append(vals)
        return Finding.create(vals_list)

    @staticmethod
    def _fmt(value, field_name=None):
        if isinstance(value, (int, float)) and not isinstance(value, bool) and (field_name or '').endswith('_rate'):
            return ('%.3f' % (value * 100)).rstrip('0').rstrip('.').replace('.', ',') + ' %'
        if isinstance(value, bool):
            return 'Sí' if value else 'No'
        if isinstance(value, (int, float)):
            if isinstance(value, float) and abs(value) < 1 and value != 0:
                return ('%.5f' % value).rstrip('0')
            return '{:,.0f}'.format(value).replace(',', '.')
        if value is None:
            return False
        return str(value)

    def findings_for_excel(self, form):
        """Hallazgos guardados (reglas + IA) en el formato que usa el constructor del Excel."""
        state_labels = dict(self.env['hr.pila.review.finding']._fields['state']._description_selection(self.env))
        res = []
        for f in form.pila_finding_ids.sorted(lambda x: (x.severity_order, x.rule_code or '', x.id)):
            res.append(dict(
                rule_code=f.rule_code or ('IA' if f.source == 'ai' else ''), severity=f.severity,
                contract_id=f.contract_id.id or None, line_id=f.line_id.id or None, title=f.title,
                message=f.message, suggestion=f.suggestion, norm=f.norm_text, field_name=f.field_name,
                current_value=f.current_value, expected_value=f.expected_value,
                difference=f.difference or None, source=f.source,
                confidence=f.confidence if f.source == 'ai' else None,
                state_label=state_labels.get(f.state), open=f.state == 'open',
            ))
        return res
