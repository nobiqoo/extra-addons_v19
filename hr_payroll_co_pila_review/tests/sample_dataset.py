# -*- coding: utf-8 -*-
"""Dataset sintético (basado en la PILA-0000000036, periodo 2026/10) para pruebas de la librería pura."""
from datetime import date


def line(id, cid, main=True, **kw):
    base = dict(id=id, contract_id=cid, main=main, leave_id=None, leave_category=None, fiscal_code='01',
                ing=' ', ret=' ', vsp=False, vst=False, sln=False, ige=False, lma=False, vac_lr=' ', avp=False, irl=0,
                tae=False, tde=False, tap=False, tdp=False, exonerated=True,
                afp_code='230301', eps_code='EPS005', ccf_code='CCF22', arl_code='14-23', arl_risk='1',
                pens_days=30, eps_days=30, arl_days=30, ccf_days=30, w_hours=220, wage=0, wage_type='F',
                global_ibc=0, pens_ibc=0, eps_ibc=0, arl_ibc=0, ccf_ibc=0, other_ibc=0,
                pens_rate=0.16, pens_cot=0, ap_vol_contributor=0, pens_total=0, fsol=0, fsub=0,
                eps_rate=0.04, eps_cot=0, arl_rate=0.00522, arl_cot=0, ccf_rate=0.04, ccf_cot=0,
                sena_rate=0, sena_cot=0, icbf_rate=0, icbf_cot=0,
                k_start=None, k_end=None, vsp_start=None, sln_start=None, sln_end=None, ige_start=None, ige_end=None,
                lma_start=None, lma_end=None, vac_start=None, vac_end=None, atep_start=None, atep_end=None)
    base.update(kw)
    return base


def contract(cid, name, employee, wage, **kw):
    c = dict(id=cid, name=name, employee=employee, employee_id=cid, doc=name.split(' ')[0], wage_period_end=wage,
             type_class='reg', fiscal_type='01', fiscal_subtype='00', risk_name='1', risk_pct=0.522, high_risk=False,
             date_start=date(2024, 1, 15), settlement_date=None, apprentice_to_worker_date=None,
             afp_name='Porvenir', eps_name='Nueva EPS', ccf_name='Compensar', arl_name='Positiva',
             wage_changes=[], payroll=dict(has_payslip=True, salarial=wage, non_salarial=0, leave_amount=0,
                                           vac_money=0, vac_paid=0, variable=0, deductions={}),
             concepts=[], leaves=[], leaves_by_id={}, previous={}, ibc_previous_month=wage, in_form=True)
    c.update(kw)
    return c


def build():
    smmlv = 1423500.0
    contracts = {}
    lines = []
    # 1. Ana: 29 días + 1 día de incapacidad (como la captura)
    c = contract(1, '1000000001 - C01', 'ANA PRUEBA UNO', 2400000)
    c['payroll'].update(salarial=2320000, leave_amount=80000,
                        deductions={'DED_PENS': -96000, 'DED_EPS': -96000})
    c['leaves'] = [dict(id=501, name='AUS-501', category='SICKNESS', type_name='Incapacidad general', date_start=date(2026, 10, 20),
                        date_end=date(2026, 10, 20), start_in_period=date(2026, 10, 20), end_in_period=date(2026, 10, 20),
                        days_in_period=1, amount_in_period=80000, auth='')]
    c['leaves_by_id'] = {501: c['leaves'][0]}
    c['previous'] = dict(form='PILA-0000000035', ibc=2400000, days=30, wage=2400000)
    c['concepts'] = [dict(payslip='NOM/2026/10/001', payslip_state='paid', code='BASICO', name='Salario básico', category='earnings', total=2320000, qty=29),
                     dict(payslip='NOM/2026/10/001', payslip_state='paid', code='EG_B2', name='Incapacidad 1-2 días', category='earnings', total=80000, qty=1, leave=True),
                     dict(payslip='NOM/2026/10/001', payslip_state='paid', code='AUX_TRANS', name='Auxilio de transporte', category='o_rights', total=0, qty=29),
                     dict(payslip='NOM/2026/10/001', payslip_state='paid', code='DED_PENS', name='Pensión trabajador', category='deductions', total=-96000, qty=1),
                     dict(payslip='NOM/2026/10/001', payslip_state='paid', code='DED_EPS', name='Salud trabajador', category='deductions', total=-96000, qty=1)]
    contracts[1] = c
    lines.append(line(1, 1, wage=2400000, global_ibc=2400000, pens_days=29, eps_days=29, arl_days=29, ccf_days=29, w_hours=213,
                      pens_ibc=2320000, eps_ibc=2320000, arl_ibc=2320000, ccf_ibc=2320000,
                      pens_cot=371200, pens_total=371200, eps_cot=92800, arl_cot=12200, ccf_cot=92800))
    lines.append(line(2, 1, main=False, leave_id=501, leave_category='SICKNESS', ige=True, wage=2400000, global_ibc=2400000,
                      pens_days=1, eps_days=1, arl_days=1, ccf_days=1, w_hours=7, pens_ibc=80000, eps_ibc=80000, arl_ibc=80000,
                      ccf_ibc=0, pens_cot=12800, pens_total=12800, eps_cot=3200, arl_rate=0, ccf_rate=0,
                      ige_start=date(2026, 10, 20), ige_end=date(2026, 10, 20)))
    # 2. Laura: salario 6.000.000, bonificación no salarial alta (regla 40 %) sin VST, FSP
    c = contract(2, '1000000002 - C01', 'LAURA PRUEBA DOS', 6000000)
    c['payroll'].update(salarial=6000000, non_salarial=5000000, variable=0,
                        deductions={'DED_PENS': -240000, 'DED_EPS': -240000, 'FOND_SOL': -30000, 'FOND_SUB': -30000})
    c['concepts'] = [dict(payslip='NOM/2026/10/002', payslip_state='paid', code='BASICO', name='Salario básico', category='earnings', total=6000000, qty=30),
                     dict(payslip='NOM/2026/10/002', payslip_state='paid', code='BON_NS', name='Bonificación no salarial', category='o_earnings', total=5000000, qty=1)]
    c['previous'] = dict(form='PILA-0000000035', ibc=6000000, days=30, wage=6000000)
    contracts[2] = c
    lines.append(line(3, 2, wage=6000000, global_ibc=6000000, pens_ibc=6000000, eps_ibc=6000000, arl_ibc=6000000, ccf_ibc=6000000,
                      pens_cot=960000, pens_total=960000, eps_cot=240000, arl_cot=31400, ccf_cot=240000, fsol=30000, fsub=30000))
    # 3. Sebastian: ingreso en el mes sin ING, cambio de salario sin VSP, tarifa ARL errada
    c = contract(3, '1000000003 - C01', 'SEBASTIAN PRUEBA TRES', 3577500, date_start=date(2026, 10, 6),
                 wage_changes=[(date(2026, 10, 20), 3577500)])
    c['payroll'].update(salarial=2981250, deductions={'DED_PENS': -119250, 'DED_EPS': -119250})
    contracts[3] = c
    lines.append(line(4, 3, wage=3577500, global_ibc=2981250, pens_days=25, eps_days=25, arl_days=25, ccf_days=25, w_hours=183,
                      pens_ibc=2981250, eps_ibc=2981250, arl_ibc=2981250, ccf_ibc=2981250, arl_rate=0.0100,
                      pens_cot=477000, pens_total=477000, eps_cot=119300, arl_cot=29900, ccf_cot=119300))
    # 4. Contrato omitido
    contracts[4] = contract(4, '1000000004 - C01', 'SUSANA PRUEBA CUATRO', 1600000, in_form=False)
    ds = dict(
        form=dict(id=36, name='PILA-0000000036', company='EMPRESA DE PRUEBA S.A.S.', nit='900000000-1', period='2026/10',
                  start=date(2026, 10, 1), end=date(2026, 10, 31), state='paid', state_label='Pagada', branch='001'),
        params=dict(smmlv=smmlv, pen_rate_employee=4.0, pen_rate_employer=12.0, eps_rate_employee=4.0, eps_rate_employer=8.5,
                    tolerance_ibc=1000, tolerance_cot=1000, variation_threshold=0.10, labor_reform=True, pension_reform=False,
                    apply_parafiscal_pila=False, take_net_salary_in_pila=False, hours_month=210,
                    fsp_table_fsol=[{'lower_limit': 4, 'upper_limit': None, 'rate': 0.5}],
                    fsp_table_fsub=[{'lower_limit': 4, 'upper_limit': 16, 'rate': 0.5}, {'lower_limit': 16, 'upper_limit': None, 'rate': 1.5}],
                    policies={'hr_payroll_co.pay_advance_vacation': False, 'hr_payroll_co.apply_parafiscal_pila': False}),
        contracts=contracts, lines=lines,
        omitted_contracts=[dict(contract_id=4, name='1000000004 - C01', employee='SUSANA PRUEBA CUATRO', amount=1600000)],
        unpaid_payslips=[], modified_after=[], has_previous_form=True,
        generated_at='2026-11-29 10:00', user='Usuario de prueba')
    return ds
