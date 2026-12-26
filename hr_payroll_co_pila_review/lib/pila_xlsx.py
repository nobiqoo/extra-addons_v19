# -*- coding: utf-8 -*-
"""
Constructor del Excel de revisión de PILA (librería pura, solo xlsxwriter).

build_xlsx(dataset, findings, contract_calc, ai=None) -> bytes
"""
import io
from datetime import date, datetime

import xlsxwriter
from xlsxwriter.utility import xl_rowcol_to_cell, xl_col_to_name

from .pila_rules import RULES, NORMS, ARL_TABLE, FSP_LEGAL, LEAVE_INDICATOR, SEVERITY_ORDER

SEV_LABEL = {'error': 'Error', 'warning': 'Advertencia', 'info': 'Informativo'}
CATEGORY_LABEL = {
    'earnings': 'Devengado (salarial)',
    'o_salarial_earnings': 'Otros devengos salariales',
    'comp_earnings': 'Ingresos complementarios (salarial)',
    'o_rights': 'Otros derechos (salarial)',
    'o_earnings': 'Otros devengos (NO salarial)',
    'non_taxed_earnings': 'Ingresos no gravados',
    'deductions': 'Deducciones',
    'contributions': 'Aportes',
    'provisions': 'Provisiones',
    'subtotals': 'Subtotales',
}
PILA_BASE = {
    'earnings': 'Salarial – integra IBC',
    'o_salarial_earnings': 'Salarial – integra IBC',
    'comp_earnings': 'Salarial – integra IBC',
    'o_rights': 'Salarial – integra IBC',
    'o_earnings': 'No salarial – integra IBC solo el exceso del 40 %',
    'non_taxed_earnings': 'No integra IBC',
    'deductions': 'Deducción',
    'contributions': 'Aporte empleador',
    'provisions': 'Provisión',
    'subtotals': '-',
}
EXCLUDED_CODES = ('PRIMA', 'PRIMA_LIQ', 'VAC_LIQ')

# Paleta Od.One (sobria)
C_HEAD = '#1F3B57'
C_BAND = '#DCE6F0'
C_ERR = '#F8D7DA'
C_WARN = '#FFF3CD'
C_INFO = '#D1ECF1'
C_OK = '#D4EDDA'


def _v(value):
    if isinstance(value, bool):
        return 'Sí' if value else 'No'
    if value is None or value is False:
        return ''
    return value


class _Book(object):

    def __init__(self):
        self.out = io.BytesIO()
        self.wb = xlsxwriter.Workbook(self.out, {'in_memory': True, 'strings_to_numbers': False,
                                                 'default_date_format': 'yyyy-mm-dd'})
        wb = self.wb
        base = {'font_name': 'Calibri', 'font_size': 10, 'valign': 'vcenter'}
        self.f = {
            'title': wb.add_format(dict(base, bold=True, font_size=16, font_color=C_HEAD)),
            'subtitle': wb.add_format(dict(base, italic=True, font_color='#555555')),
            'h': wb.add_format(dict(base, bold=True, font_color='white', bg_color=C_HEAD, border=1,
                                    text_wrap=True, align='center')),
            'band': wb.add_format(dict(base, bold=True, bg_color=C_BAND, border=1, align='center')),
            'txt': wb.add_format(dict(base, border=1)),
            'wrap': wb.add_format(dict(base, border=1, text_wrap=True, valign='top')),
            'bold': wb.add_format(dict(base, bold=True, border=1)),
            'money': wb.add_format(dict(base, border=1, num_format='#,##0;[Red]-#,##0')),
            'money_b': wb.add_format(dict(base, border=1, bold=True, num_format='#,##0;[Red]-#,##0')),
            'money2': wb.add_format(dict(base, border=1, num_format='#,##0.00;[Red]-#,##0.00')),
            'int': wb.add_format(dict(base, border=1, num_format='0', align='center')),
            'rate': wb.add_format(dict(base, border=1, num_format='0.000%')),
            'pct': wb.add_format(dict(base, border=1, num_format='0.0%;[Red]-0.0%')),
            'date': wb.add_format(dict(base, border=1, num_format='yyyy-mm-dd', align='center')),
            'center': wb.add_format(dict(base, border=1, align='center')),
            'err': wb.add_format(dict(base, border=1, bg_color=C_ERR)),
            'warn': wb.add_format(dict(base, border=1, bg_color=C_WARN)),
            'info': wb.add_format(dict(base, border=1, bg_color=C_INFO)),
            'ok': wb.add_format(dict(base, border=1, bg_color=C_OK)),
            'k_err': wb.add_format(dict(base, bold=True, font_size=20, align='center', bg_color=C_ERR, border=1)),
            'k_warn': wb.add_format(dict(base, bold=True, font_size=20, align='center', bg_color=C_WARN, border=1)),
            'k_info': wb.add_format(dict(base, bold=True, font_size=20, align='center', bg_color=C_INFO, border=1)),
            'k_lbl': wb.add_format(dict(base, bold=True, align='center', border=1, bg_color=C_BAND)),
            'cf_red': wb.add_format({'bg_color': C_ERR, 'font_color': '#9C0006'}),
            'cf_yel': wb.add_format({'bg_color': C_WARN}),
            'cf_grn': wb.add_format({'bg_color': C_OK, 'font_color': '#155724'}),
        }

    def close(self):
        self.wb.close()
        self.out.seek(0)
        return self.out.read()


def _write_cell(ws, r, c, value, fmt, f):
    if isinstance(value, (datetime, date)):
        ws.write_datetime(r, c, datetime(value.year, value.month, value.day), f['date'])
    elif isinstance(value, bool):
        ws.write(r, c, 'Sí' if value else 'No', f['center'])
    elif value is None or value is False:
        ws.write_blank(r, c, None, fmt)
    else:
        ws.write(r, c, value, fmt)


def _header(ws, f, title, ds, subtitle=None):
    form = ds['form']
    ws.write(0, 0, title, f['title'])
    ws.write(1, 0, '%s · %s · Periodo %s · NIT %s' % (form['name'], form['company'], form['period'], form.get('nit') or ''),
             f['subtitle'])
    if subtitle:
        ws.write(2, 0, subtitle, f['subtitle'])


# --------------------------------------------------------------------------- #
def build_xlsx(ds, findings, calc, ai=None):
    book = _Book()
    f = book.f
    wb = book.wb
    contracts = ds['contracts']
    lines = ds['lines']
    smmlv = ds['params']['smmlv']
    ai = ai or {}
    # La hoja Hallazgos lista todos (soporte de auditoría); contadores, dictamen y recomendaciones solo los abiertos
    all_findings = findings
    findings = [x for x in findings if x.get('open', True)]

    by_line = {}
    by_contract = {}
    for fd in findings:
        if fd.get('line_id'):
            by_line.setdefault(fd['line_id'], []).append(fd)
        if fd.get('contract_id'):
            by_contract.setdefault(fd['contract_id'], []).append(fd)

    ws_sum = wb.add_worksheet('Resumen')
    ws_find = wb.add_worksheet('Hallazgos')
    ws_det = wb.add_worksheet('Detalle PILA')
    ws_base = wb.add_worksheet('Base IBC')
    ws_cross = wb.add_worksheet('Cruce nómina vs PILA')
    ws_conc = wb.add_worksheet('Conceptos de nómina')
    ws_nov = wb.add_worksheet('Novedades')
    ws_var = wb.add_worksheet('Variaciones')
    ws_adm = wb.add_worksheet('Por administradora')
    ws_norm = wb.add_worksheet('Normativa y parámetros')
    ws_ai = wb.add_worksheet('Análisis IA') if (ai.get('summary') or any(x.get('source') == 'ai' for x in findings)) else None

    # ===================================================================== #
    # DETALLE PILA (se arma primero para referenciar celdas en el resumen)
    # ===================================================================== #
    _header(ws_det, f, 'Detalle de la planilla con recálculo', ds,
            'Columnas "Recalc." usan fórmula: REDONDEAR.MAS(IBC × tarifa) al múltiplo de 100 (Decreto 1990/2016). '
            'Las diferencias distintas de cero quedan en rojo.')
    cols = [
        # (grupo, encabezado, key|callable, formato, ancho)
        ('Identificación', 'Id línea', 'id', 'int', 8),
        ('Identificación', 'Contrato', lambda l: contracts[l['contract_id']]['name'], 'txt', 16),
        ('Identificación', 'Documento', lambda l: contracts[l['contract_id']].get('doc'), 'txt', 13),
        ('Identificación', 'Empleado', lambda l: contracts[l['contract_id']]['employee'], 'txt', 32),
        ('Identificación', 'Tipo cotizante', 'fiscal_code', 'center', 9),
        ('Identificación', 'Subtipo', lambda l: contracts[l['contract_id']].get('fiscal_subtype') or '00', 'center', 8),
        ('Identificación', 'Clase contrato', lambda l: contracts[l['contract_id']].get('type_class'), 'center', 8),
        ('Identificación', 'Principal', 'main', 'center', 8),
        ('Identificación', 'Novedad', lambda l: 'Principal' if l['main'] else LEAVE_INDICATOR.get(l.get('leave_category'), l.get('leave_category') or ''), 'txt', 12),
        ('Indicadores', 'ING', 'ing', 'center', 5),
        ('Indicadores', 'RET', 'ret', 'center', 5),
        ('Indicadores', 'VSP', 'vsp', 'center', 5),
        ('Indicadores', 'VST', 'vst', 'center', 5),
        ('Indicadores', 'SLN', 'sln', 'center', 5),
        ('Indicadores', 'IGE', 'ige', 'center', 5),
        ('Indicadores', 'LMA', 'lma', 'center', 5),
        ('Indicadores', 'VAC-LR', 'vac_lr', 'center', 6),
        ('Indicadores', 'AVP', 'avp', 'center', 5),
        ('Indicadores', 'IRL días', 'irl', 'int', 6),
        ('Indicadores', 'TAE/TDE/TAP/TDP', lambda l: ''.join(k.upper() + ' ' for k in ('tae', 'tde', 'tap', 'tdp') if l.get(k)), 'txt', 10),
        ('Indicadores', 'Exonerado', 'exonerated', 'center', 8),
        ('Códigos', 'AFP', 'afp_code', 'center', 9),
        ('Códigos', 'EPS', 'eps_code', 'center', 9),
        ('Códigos', 'CCF', 'ccf_code', 'center', 9),
        ('Códigos', 'ARL', 'arl_code', 'center', 8),
        ('Códigos', 'Clase riesgo', 'arl_risk', 'center', 6),
        ('Días', 'Días pensión', 'pens_days', 'int', 7),
        ('Días', 'Días salud', 'eps_days', 'int', 7),
        ('Días', 'Días ARL', 'arl_days', 'int', 7),
        ('Días', 'Días CCF', 'ccf_days', 'int', 7),
        ('Días', 'Horas', 'w_hours', 'int', 7),
        ('Salario', 'Salario básico', 'wage', 'money', 13),
        ('Salario', 'Tipo salario', 'wage_type', 'center', 7),
        ('IBC', 'IBC global', 'global_ibc', 'money', 13),
        ('IBC', 'IBC pensión', 'pens_ibc', 'money', 13),
        ('IBC', 'IBC salud', 'eps_ibc', 'money', 13),
        ('IBC', 'IBC ARL', 'arl_ibc', 'money', 13),
        ('IBC', 'IBC CCF', 'ccf_ibc', 'money', 13),
        ('IBC', 'IBC otros parafiscales', 'other_ibc', 'money', 13),
        ('IBC', 'IBC mínimo (SMMLV prop.)', '__min_ibc', 'money', 13),
        ('Pensión', 'Tarifa pensión', 'pens_rate', 'rate', 8),
        ('Pensión', 'Cotización pensión', 'pens_cot', 'money', 12),
        ('Pensión', 'Recalc. pensión', '__r_pens', 'money', 12),
        ('Pensión', 'Dif. pensión', '__d_pens', 'money', 10),
        ('Pensión', 'FSP solidaridad', 'fsol', 'money', 10),
        ('Pensión', 'FSP subsistencia', 'fsub', 'money', 10),
        ('Pensión', 'Vol. afiliado', 'ap_vol_contributor', 'money', 10),
        ('Pensión', 'Total pensión', 'pens_total', 'money', 12),
        ('Salud', 'Tarifa salud', 'eps_rate', 'rate', 8),
        ('Salud', 'Cotización salud', 'eps_cot', 'money', 12),
        ('Salud', 'Recalc. salud', '__r_eps', 'money', 12),
        ('Salud', 'Dif. salud', '__d_eps', 'money', 10),
        ('ARL', 'Tarifa ARL', 'arl_rate', 'rate', 8),
        ('ARL', 'Cotización ARL', 'arl_cot', 'money', 12),
        ('ARL', 'Recalc. ARL', '__r_arl', 'money', 12),
        ('ARL', 'Dif. ARL', '__d_arl', 'money', 10),
        ('CCF', 'Tarifa CCF', 'ccf_rate', 'rate', 8),
        ('CCF', 'Cotización CCF', 'ccf_cot', 'money', 12),
        ('CCF', 'Recalc. CCF', '__r_ccf', 'money', 12),
        ('CCF', 'Dif. CCF', '__d_ccf', 'money', 10),
        ('Parafiscales', 'Tarifa SENA', 'sena_rate', 'rate', 8),
        ('Parafiscales', 'Cotización SENA', 'sena_cot', 'money', 12),
        ('Parafiscales', 'Recalc. SENA', '__r_sena', 'money', 12),
        ('Parafiscales', 'Tarifa ICBF', 'icbf_rate', 'rate', 8),
        ('Parafiscales', 'Cotización ICBF', 'icbf_cot', 'money', 12),
        ('Parafiscales', 'Recalc. ICBF', '__r_icbf', 'money', 12),
        ('Parafiscales', 'Dif. parafiscales', '__d_para', 'money', 10),
        ('Total', 'Total aportes línea', '__total', 'money', 13),
        ('Fechas', 'Fecha ingreso', 'k_start', 'date', 11),
        ('Fechas', 'Fecha retiro', 'k_end', 'date', 11),
        ('Fechas', 'Inicio VSP', 'vsp_start', 'date', 11),
        ('Fechas', 'Inicio novedad', lambda l: l.get('sln_start') or l.get('ige_start') or l.get('lma_start') or l.get('vac_start') or l.get('atep_start'), 'date', 11),
        ('Fechas', 'Fin novedad', lambda l: l.get('sln_end') or l.get('ige_end') or l.get('lma_end') or l.get('vac_end') or l.get('atep_end'), 'date', 11),
        ('Revisión', 'N.º hallazgos', lambda l: len(by_line.get(l['id'], [])), 'int', 8),
        ('Revisión', 'Severidad máx.', lambda l: SEV_LABEL.get(min((x['severity'] for x in by_line.get(l['id'], [])),
                                                                     key=lambda s: SEVERITY_ORDER.get(s, 9), default=None), ''), 'center', 11),
        ('Revisión', 'Hallazgos y sugerencias', lambda l: '\n'.join('[%s] %s → %s' % (x['rule_code'], x['title'], x['suggestion'])
                                                                    for x in by_line.get(l['id'], [])), 'wrap', 70),
    ]
    col_idx = {}
    for i, c in enumerate(cols):
        if isinstance(c[2], str):
            col_idx[c[2]] = i
    H = 4  # fila de encabezado
    # bandas de grupo
    start = 0
    for i in range(1, len(cols) + 1):
        if i == len(cols) or cols[i][0] != cols[start][0]:
            if i - 1 > start:
                ws_det.merge_range(H - 1, start, H - 1, i - 1, cols[start][0], f['band'])
            else:
                ws_det.write(H - 1, start, cols[start][0], f['band'])
            start = i
    for i, c in enumerate(cols):
        ws_det.write(H, i, c[1], f['h'])
        ws_det.set_column(i, i, c[4])
    ws_det.set_row(H, 32)

    def cell(key, r):
        return xl_rowcol_to_cell(r, col_idx[key])

    sorted_lines = sorted(lines, key=lambda l: (contracts[l['contract_id']]['employee'] or '', not l['main'], l['id']))
    first_data = H + 1
    for n, l in enumerate(sorted_lines):
        r = first_data + n
        for i, c in enumerate(cols):
            key = c[2]
            fmt = f[c[3]]
            if callable(key):
                _write_cell(ws_det, r, i, key(l), fmt, f)
            elif key.startswith('__'):
                if key == '__min_ibc':
                    ws_det.write_formula(r, i, '=ROUND(%s/30*%s,0)' % (smmlv, cell('eps_days', r)), fmt)
                elif key.startswith('__r_'):
                    m = {'pens': ('pens_ibc', 'pens_rate'), 'eps': ('eps_ibc', 'eps_rate'),
                         'arl': ('arl_ibc', 'arl_rate'), 'ccf': ('ccf_ibc', 'ccf_rate'),
                         'sena': ('other_ibc', 'sena_rate'), 'icbf': ('other_ibc', 'icbf_rate')}[key[4:]]
                    ws_det.write_formula(r, i, '=IF(ROUND(%s*%s,2)<=0,0,CEILING(ROUND(%s*%s,2),100))'
                                         % (cell(m[0], r), cell(m[1], r), cell(m[0], r), cell(m[1], r)), fmt)
                elif key.startswith('__d_'):
                    k = key[4:]
                    if k == 'para':
                        ws_det.write_formula(r, i, '=(%s+%s)-(%s+%s)' % (
                            cell('sena_cot', r), cell('icbf_cot', r), cell('__r_sena', r), cell('__r_icbf', r)), fmt)
                    else:
                        ws_det.write_formula(r, i, '=%s-%s' % (cell(k + '_cot', r), cell('__r_' + k, r)), fmt)
                elif key == '__total':
                    ws_det.write_formula(r, i, '=%s+%s+%s+%s+%s+%s+%s+%s' % (
                        cell('pens_total', r), cell('fsol', r), cell('fsub', r), cell('eps_cot', r),
                        cell('arl_cot', r), cell('ccf_cot', r), cell('sena_cot', r), cell('icbf_cot', r)), fmt)
            else:
                val = l.get(key)
                if key in ('ing', 'ret', 'vac_lr', 'wage_type') and val == ' ':
                    val = ''
                _write_cell(ws_det, r, i, val, fmt, f)
        if by_line.get(l['id']):
            ws_det.set_row(r, 15 * min(len(by_line[l['id']]), 6))
    last_data = first_data + max(len(sorted_lines), 1) - 1
    tot_row = last_data + 1
    ws_det.write(tot_row, 0, 'TOTALES', f['bold'])
    money_keys = [c[2] for c in cols if isinstance(c[2], str) and c[3] == 'money']
    for k in money_keys:
        i = col_idx[k]
        ws_det.write_formula(tot_row, i, '=SUBTOTAL(9,%s:%s)' % (
            xl_rowcol_to_cell(first_data, i), xl_rowcol_to_cell(last_data, i)), f['money_b'])
    for k in ('pens_days', 'eps_days'):
        i = col_idx[k]
        ws_det.write_formula(tot_row, i, '=SUBTOTAL(9,%s:%s)' % (
            xl_rowcol_to_cell(first_data, i), xl_rowcol_to_cell(last_data, i)), f['int'])
    ws_det.autofilter(H, 0, last_data, len(cols) - 1)
    ws_det.freeze_panes(H + 1, 4)
    for k in ('__d_pens', '__d_eps', '__d_arl', '__d_ccf', '__d_para'):
        i = col_idx[k]
        ws_det.conditional_format(first_data, i, last_data, i, {
            'type': 'cell', 'criteria': '!=', 'value': 0, 'format': f['cf_red']})
    # IBC por debajo del mínimo
    i_ibc, i_min = col_idx['eps_ibc'], col_idx['__min_ibc']
    ws_det.conditional_format(first_data, i_ibc, last_data, i_ibc, {
        'type': 'formula', 'criteria': '=AND(%s>0,%s+1<%s)' % (
            xl_rowcol_to_cell(first_data, i_ibc, col_abs=True), xl_rowcol_to_cell(first_data, i_ibc, col_abs=True),
            xl_rowcol_to_cell(first_data, i_min, col_abs=True)), 'format': f['cf_red']})
    sev_col = len(cols) - 2
    ws_det.conditional_format(first_data, sev_col, last_data, sev_col, {
        'type': 'cell', 'criteria': '==', 'value': '"Error"', 'format': f['cf_red']})
    ws_det.conditional_format(first_data, sev_col, last_data, sev_col, {
        'type': 'cell', 'criteria': '==', 'value': '"Advertencia"', 'format': f['cf_yel']})

    def det_sum(key):
        i = col_idx[key]
        return "'Detalle PILA'!%s" % xl_rowcol_to_cell(tot_row, i, row_abs=True, col_abs=True)

    # ===================================================================== #
    # HALLAZGOS
    # ===================================================================== #
    _header(ws_find, f, 'Hallazgos y sugerencias', ds,
            'Ordenados por severidad. Origen "Regla" = motor normativo; "IA" = asistente de IA. Use el filtro para revisar por empleado o regla.')
    hcols = [('Severidad', 12), ('Regla', 7), ('Origen', 7), ('Empleado', 30), ('Contrato', 15), ('Id línea', 8),
             ('Hallazgo', 38), ('Detalle', 70), ('Campo', 12), ('Valor actual', 14), ('Valor esperado', 14),
             ('Diferencia', 12), ('Sugerencia', 60), ('Norma', 55), ('Confianza IA', 9), ('Estado', 10)]
    for i, (h, w) in enumerate(hcols):
        ws_find.write(4, i, h, f['h'])
        ws_find.set_column(i, i, w)
    for n, fd in enumerate(all_findings):
        r = 5 + n
        c = contracts.get(fd.get('contract_id')) or {}
        sevfmt = {'error': f['err'], 'warning': f['warn']}.get(fd['severity'], f['info'])
        ws_find.write(r, 0, SEV_LABEL.get(fd['severity'], fd['severity']), sevfmt)
        ws_find.write(r, 1, fd.get('rule_code') or '', f['center'])
        ws_find.write(r, 2, 'IA' if fd.get('source') == 'ai' else 'Regla', f['center'])
        ws_find.write(r, 3, c.get('employee') or '(planilla)', f['txt'])
        ws_find.write(r, 4, c.get('name') or '', f['txt'])
        _write_cell(ws_find, r, 5, fd.get('line_id'), f['int'], f)
        ws_find.write(r, 6, fd.get('title') or '', f['wrap'])
        ws_find.write(r, 7, fd.get('message') or '', f['wrap'])
        ws_find.write(r, 8, fd.get('field_name') or '', f['txt'])
        for j, k in ((9, 'current_value'), (10, 'expected_value'), (11, 'difference')):
            v = fd.get(k)
            if isinstance(v, bool):
                ws_find.write(r, j, 'Sí' if v else 'No', f['center'])
            elif isinstance(v, (int, float)):
                ws_find.write_number(r, j, v, f['money2'] if abs(v) < 1 and v != 0 else f['money'])
            else:
                _write_cell(ws_find, r, j, v if v not in (None, False) else '', f['txt'], f)
        ws_find.write(r, 12, fd.get('suggestion') or '', f['wrap'])
        ws_find.write(r, 13, fd.get('norm') or '', f['wrap'])
        _write_cell(ws_find, r, 14, fd.get('confidence'), f['pct'], f)
        ws_find.write(r, 15, fd.get('state_label') or 'Abierto', f['center'])
    if findings:
        ws_find.autofilter(4, 0, 4 + len(all_findings), len(hcols) - 1)
    else:
        ws_find.write(5, 0, 'Sin hallazgos: la planilla supera todas las reglas activas.', f['ok'])
    ws_find.freeze_panes(5, 4)

    # ===================================================================== #
    # BASE IBC POR EMPLEADO (fórmulas auditables)
    # ===================================================================== #
    _header(ws_base, f, 'Reconstrucción del IBC desde la nómina', ds,
            'Ley 1393/2010 art. 30: si los pagos no salariales superan el 40 % de la remuneración total, el exceso integra el IBC. '
            'Integral: 70 % (Ley 789/2002 art. 49). Tope 25 SMMLV. Celdas en azul = fórmula.')
    bcols = ['Contrato', 'Empleado', 'Clase', 'Salario contrato', 'Días esperados', 'Días salud PILA',
             'Salarial (sin ausencias)', 'No salarial', 'Remuneración total', '40 % remuneración', 'Exceso no salarial',
             'Ausencias (valor reconocido)', 'Factor', 'IBC principal recalculado', 'IBC principal PILA', 'Diferencia',
             'IBC total PILA (todas las líneas)', 'IBC global PILA', 'Total devengado', '¿< 10 SMMLV?', 'Exoneración esperada',
             'Exonerado en PILA', 'FSP % legal', 'Devengos variables', 'N.º hallazgos', 'Conclusión']
    widths = [15, 30, 8, 13, 8, 8, 14, 13, 14, 13, 13, 14, 7, 15, 15, 12, 15, 14, 14, 8, 10, 10, 8, 13, 8, 50]
    for i, h in enumerate(bcols):
        ws_base.write(4, i, h, f['h'])
        ws_base.set_column(i, i, widths[i])
    ws_base.set_row(4, 42)
    blue = wb.add_format({'font_name': 'Calibri', 'font_size': 10, 'border': 1, 'num_format': '#,##0;[Red]-#,##0',
                          'font_color': '#1F4E79', 'bg_color': '#EEF4FA'})
    r = 5
    for cid in sorted(calc, key=lambda x: contracts[x]['employee'] or ''):
        k = calc[cid]
        c = contracts[cid]
        ws_base.write(r, 0, c['name'], f['txt'])
        ws_base.write(r, 1, c['employee'], f['txt'])
        ws_base.write(r, 2, c.get('type_class') or '', f['center'])
        ws_base.write_number(r, 3, c.get('wage_period_end') or 0, f['money'])
        ws_base.write_number(r, 4, k['expected_days'], f['int'])
        ws_base.write_number(r, 5, k['eps_days'], f['int'])
        ws_base.write_number(r, 6, k['salarial'], f['money'])
        ws_base.write_number(r, 7, k['non_salarial'], f['money'])
        ws_base.write_formula(r, 8, '=G%d+H%d' % (r + 1, r + 1), blue)
        ws_base.write_formula(r, 9, '=I%d*0.4' % (r + 1), blue)
        ws_base.write_formula(r, 10, '=MAX(0,H%d-J%d)' % (r + 1, r + 1), blue)
        ws_base.write_number(r, 11, k['leave_amount'], f['money'])
        ws_base.write_number(r, 12, k['factor'], f['money2'])
        main_days = next((l['eps_days'] for l in lines if l['contract_id'] == cid and l['main']), 0) or 0
        # IBC principal = MIN(MAX((salarial+ausencias+exceso)*factor tope 25 SMMLV - ausencias*factor, SMMLV/30*días), 25*SMMLV/30*días)
        ws_base.write_formula(r, 13, '=IF(%d=0,0,ROUNDUP(MIN(MAX(MIN((G{r}+L{r}+K{r})*M{r},25*%s)-L{r}*M{r},%s/30*%d),25*%s/30*%d),0))'
                              .replace('{r}', str(r + 1)) % (main_days, smmlv, smmlv, main_days, smmlv, main_days), blue)
        ws_base.write_number(r, 14, k['main_ibc'] or 0, f['money'])
        ws_base.write_formula(r, 15, '=O%d-N%d' % (r + 1, r + 1), blue)
        ws_base.write_number(r, 16, k['ibc_sum'], f['money'])
        ws_base.write_number(r, 17, k['global_ibc'] or 0, f['money'])
        ws_base.write_number(r, 18, k['total_dev'], f['money'])
        ws_base.write_formula(r, 19, '=IF(S%d<10*%s,"Sí","No")' % (r + 1, smmlv), f['center'])
        ws_base.write(r, 20, 'Sí' if k['exp_exonerated'] else 'No', f['center'])
        ws_base.write(r, 21, 'Sí' if k['exonerated'] else 'No', f['center'])
        ws_base.write_number(r, 22, k['fsp_rate'] / 100.0, f['pct'])
        ws_base.write_number(r, 23, k['variable'], f['money'])
        nf = len(by_contract.get(cid, []))
        ws_base.write_number(r, 24, nf, f['int'])
        errs = [x for x in by_contract.get(cid, []) if x['severity'] == 'error']
        concl = 'OK' if not nf else ('%d error(es): %s' % (len(errs), ', '.join(sorted({x['rule_code'] for x in errs})))
                                     if errs else 'Revisar advertencias')
        ws_base.write(r, 25, concl, f['ok'] if concl == 'OK' else (f['err'] if errs else f['warn']))
        r += 1
    if r > 5:
        ws_base.conditional_format(5, 15, r - 1, 15, {'type': 'formula',
                                                      'criteria': '=ABS($P6)>%s' % ds['params'].get('tolerance_ibc', 1000),
                                                      'format': f['cf_red']})
        ws_base.conditional_format(5, 21, r - 1, 21, {'type': 'formula', 'criteria': '=$V6<>$U6', 'format': f['cf_red']})
        ws_base.autofilter(4, 0, r - 1, len(bcols) - 1)
    ws_base.freeze_panes(5, 2)

    # ===================================================================== #
    # CRUCE NÓMINA VS PILA
    # ===================================================================== #
    _header(ws_cross, f, 'Cruce de descuentos de nómina contra la planilla', ds,
            'Aporte del trabajador esperado = IBC reportado × tarifa del trabajador. Una diferencia indica descuento de más o de menos al empleado.')
    pen_ee = ds['params']['pen_rate_employee'] / 100.0
    eps_ee = ds['params']['eps_rate_employee'] / 100.0
    ccols = ['Contrato', 'Empleado', 'IBC pensión PILA', 'Aporte trabajador pensión (PILA)', 'Descuento pensión nómina', 'Dif. pensión',
             'IBC salud PILA', 'Aporte trabajador salud (PILA)', 'Descuento salud nómina', 'Dif. salud',
             'FSP PILA', 'FSP nómina', 'Dif. FSP', 'Pensión total PILA', 'Aporte empleador pensión', 'Salud total PILA',
             'Aporte empleador salud', 'ARL', 'CCF', 'SENA', 'ICBF', 'Costo empleador seguridad social', 'Sugerencia']
    cw = [15, 30, 13, 13, 13, 11, 13, 13, 13, 11, 11, 11, 10, 13, 13, 13, 13, 11, 11, 11, 11, 14, 50]
    for i, h in enumerate(ccols):
        ws_cross.write(4, i, h, f['h'])
        ws_cross.set_column(i, i, cw[i])
    ws_cross.set_row(4, 42)
    r = 5
    agg = {}
    for l in lines:
        a = agg.setdefault(l['contract_id'], dict(pens_ibc=0, eps_ibc=0, pee=0, eee=0, fsp=0, pens=0, eps=0, arl=0, ccf=0, sena=0, icbf=0))
        a['pens_ibc'] += l['pens_ibc'] or 0
        a['eps_ibc'] += l['eps_ibc'] or 0
        if l['pens_days'] and not l['sln'] and l['pens_rate']:
            a['pee'] += (l['pens_ibc'] or 0) * pen_ee
        if l['eps_days'] and not l['sln'] and l['eps_rate']:
            a['eee'] += (l['eps_ibc'] or 0) * eps_ee
        a['fsp'] += (l['fsol'] or 0) + (l['fsub'] or 0)
        a['pens'] += (l['pens_cot'] or 0)
        a['eps'] += l['eps_cot'] or 0
        a['arl'] += l['arl_cot'] or 0
        a['ccf'] += l['ccf_cot'] or 0
        a['sena'] += l['sena_cot'] or 0
        a['icbf'] += l['icbf_cot'] or 0
    tol = ds['params'].get('tolerance_cot', 1000)
    for cid in sorted(agg, key=lambda x: contracts[x]['employee'] or ''):
        a = agg[cid]
        c = contracts[cid]
        ded = (c.get('payroll') or {}).get('deductions', {})
        R = r + 1
        ws_cross.write(r, 0, c['name'], f['txt'])
        ws_cross.write(r, 1, c['employee'], f['txt'])
        ws_cross.write_number(r, 2, a['pens_ibc'], f['money'])
        ws_cross.write_number(r, 3, round(a['pee']), f['money'])
        ws_cross.write_number(r, 4, abs(ded.get('DED_PENS', 0)) + abs(ded.get('DED_PENS_PUBLIC', 0)) + abs(ded.get('DED_PENS_ACCAI', 0)), f['money'])
        ws_cross.write_formula(r, 5, '=E%d-D%d' % (R, R), blue)
        ws_cross.write_number(r, 6, a['eps_ibc'], f['money'])
        ws_cross.write_number(r, 7, round(a['eee']), f['money'])
        ws_cross.write_number(r, 8, abs(ded.get('DED_EPS', 0)), f['money'])
        ws_cross.write_formula(r, 9, '=I%d-H%d' % (R, R), blue)
        ws_cross.write_number(r, 10, a['fsp'], f['money'])
        ws_cross.write_number(r, 11, abs(ded.get('FOND_SOL', 0)) + abs(ded.get('FOND_SUB', 0)), f['money'])
        ws_cross.write_formula(r, 12, '=L%d-K%d' % (R, R), blue)
        ws_cross.write_number(r, 13, a['pens'], f['money'])
        ws_cross.write_formula(r, 14, '=N%d-D%d' % (R, R), blue)
        ws_cross.write_number(r, 15, a['eps'], f['money'])
        ws_cross.write_formula(r, 16, '=P%d-H%d' % (R, R), blue)
        for j, k in ((17, 'arl'), (18, 'ccf'), (19, 'sena'), (20, 'icbf')):
            ws_cross.write_number(r, j, a[k], f['money'])
        ws_cross.write_formula(r, 21, '=O%d+Q%d+R%d+S%d+T%d+U%d' % (R, R, R, R, R, R), blue)
        ws_cross.write_formula(r, 22, '=IF(AND(ABS(F{0})<={1},ABS(J{0})<={1},ABS(M{0})<={1}),"Cuadra",'
                                      'IF(OR(F{0}>{1},J{0}>{1}),"Se descontó de más al trabajador: reintegrar o ajustar en la próxima nómina",'
                                      'IF(OR(F{0}<-{1},J{0}<-{1}),"Se descontó de menos: descontar la diferencia o revisar el IBC de la PILA",'
                                      '"Revisar FSP: base IBD de nómina vs IBC global de PILA")))'.format(R, tol), f['wrap'])
        r += 1
    if r > 5:
        ws_cross.write(r, 1, 'TOTALES', f['bold'])
        for j in range(2, 22):
            col = xl_col_to_name(j)
            ws_cross.write_formula(r, j, '=SUM(%s6:%s%d)' % (col, col, r), f['money_b'])
        for j in (5, 9, 12):
            ws_cross.conditional_format(5, j, r - 1, j, {'type': 'cell', 'criteria': 'not between',
                                                         'minimum': -tol, 'maximum': tol, 'format': f['cf_red']})
        ws_cross.autofilter(4, 0, r - 1, len(ccols) - 1)
    ws_cross.freeze_panes(5, 2)

    # ===================================================================== #
    # CONCEPTOS DE NÓMINA
    # ===================================================================== #
    _header(ws_conc, f, 'Conceptos de nómina del periodo por empleado', ds,
            'Nóminas cuyo periodo se cruza con el de la planilla. Use esta hoja para validar qué conceptos integran el IBC.')
    kcols = ['Contrato', 'Empleado', 'Nómina', 'Estado nómina', 'Código', 'Concepto', 'Categoría', 'Tratamiento en PILA',
             'Asociado a ausencia', 'Cantidad', 'Total', 'Integra IBC']
    kw = [15, 30, 14, 10, 14, 34, 28, 38, 10, 9, 14, 10]
    for i, h in enumerate(kcols):
        ws_conc.write(4, i, h, f['h'])
        ws_conc.set_column(i, i, kw[i])
    r = 5
    for cid in sorted(contracts, key=lambda x: contracts[x]['employee'] or ''):
        c = contracts[cid]
        for k in sorted(c.get('concepts', []), key=lambda x: (x.get('payslip') or '', x.get('category') or '', x.get('code') or '')):
            integrates = k.get('category') in ('earnings', 'o_salarial_earnings', 'comp_earnings', 'o_rights') \
                and k.get('code') not in EXCLUDED_CODES
            treat = PILA_BASE.get(k.get('category'), '')
            if k.get('code') in EXCLUDED_CODES:
                treat = 'Excluido (prima / vacaciones compensadas en liquidación)'
            if k.get('leave'):
                treat += ' (vía línea de novedad)'
            ws_conc.write(r, 0, c['name'], f['txt'])
            ws_conc.write(r, 1, c['employee'], f['txt'])
            ws_conc.write(r, 2, k.get('payslip') or '', f['txt'])
            ws_conc.write(r, 3, k.get('payslip_state') or '', f['center'] if k.get('payslip_state') == 'paid' else f['warn'])
            ws_conc.write(r, 4, k.get('code') or '', f['txt'])
            ws_conc.write(r, 5, k.get('name') or '', f['txt'])
            ws_conc.write(r, 6, CATEGORY_LABEL.get(k.get('category'), k.get('category') or ''), f['txt'])
            ws_conc.write(r, 7, treat, f['txt'])
            ws_conc.write(r, 8, 'Sí' if k.get('leave') else 'No', f['center'])
            _write_cell(ws_conc, r, 9, k.get('qty'), f['money2'], f)
            ws_conc.write_number(r, 10, k.get('total') or 0, f['money'])
            ws_conc.write(r, 11, 'Sí' if integrates else ('40 %' if k.get('category') == 'o_earnings' else 'No'), f['center'])
            r += 1
    if r > 5:
        ws_conc.autofilter(4, 0, r - 1, len(kcols) - 1)
    ws_conc.freeze_panes(5, 2)

    # ===================================================================== #
    # NOVEDADES
    # ===================================================================== #
    _header(ws_nov, f, 'Ausencias del periodo vs novedades de la planilla', ds)
    ncols = ['Contrato', 'Empleado', 'Ausencia', 'Tipo', 'Indicador PILA', 'Inicio ausencia', 'Fin ausencia',
             'Inicio en periodo', 'Fin en periodo', 'Días en periodo', 'Valor en periodo', 'Autorización EPS',
             'Línea PILA', 'Días PILA', 'IBC PILA', 'Diferencia días', 'Estado']
    nw = [15, 30, 14, 26, 12, 11, 11, 11, 11, 8, 13, 14, 9, 8, 13, 8, 30]
    for i, h in enumerate(ncols):
        ws_nov.write(4, i, h, f['h'])
        ws_nov.set_column(i, i, nw[i])
    r = 5
    line_by_leave = {}
    for l in lines:
        if l.get('leave_id'):
            line_by_leave.setdefault(l['leave_id'], []).append(l)
    for cid in sorted(contracts, key=lambda x: contracts[x]['employee'] or ''):
        c = contracts[cid]
        for lv in c.get('leaves', []):
            ls = line_by_leave.get(lv['id'], [])
            d = sum(x['eps_days'] or 0 for x in ls)
            ws_nov.write(r, 0, c['name'], f['txt'])
            ws_nov.write(r, 1, c['employee'], f['txt'])
            ws_nov.write(r, 2, lv['name'] or '', f['txt'])
            ws_nov.write(r, 3, lv.get('type_name') or lv['category'], f['txt'])
            ws_nov.write(r, 4, LEAVE_INDICATOR.get(lv['category'], 'No aplica'), f['center'])
            for j, k in ((5, 'date_start'), (6, 'date_end'), (7, 'start_in_period'), (8, 'end_in_period')):
                _write_cell(ws_nov, r, j, lv.get(k), f['date'], f)
            ws_nov.write_number(r, 9, lv['days_in_period'], f['int'])
            ws_nov.write_number(r, 10, lv.get('amount_in_period') or 0, f['money'])
            ws_nov.write(r, 11, lv.get('auth') or '', f['txt'])
            ws_nov.write(r, 12, ', '.join(str(x['id']) for x in ls), f['center'])
            ws_nov.write_number(r, 13, d, f['int'])
            ws_nov.write_number(r, 14, sum(x['eps_ibc'] or 0 for x in ls), f['money'])
            ws_nov.write_formula(r, 15, '=N%d-J%d' % (r + 1, r + 1), blue)
            if lv['category'] not in LEAVE_INDICATOR:
                st, fm = 'No requiere novedad (vacaciones en dinero)', f['info']
            elif not ls:
                st, fm = 'FALTA la novedad en la planilla', f['err']
            elif d != lv['days_in_period']:
                st, fm = 'Días diferentes: revisar día 31 / febrero', f['warn']
            else:
                st, fm = 'OK', f['ok']
            ws_nov.write(r, 16, st, fm)
            r += 1
    if r == 5:
        ws_nov.write(5, 0, 'No hay ausencias registradas en el periodo.', f['info'])
    else:
        ws_nov.autofilter(4, 0, r - 1, len(ncols) - 1)
    ws_nov.freeze_panes(5, 2)

    # ===================================================================== #
    # VARIACIONES
    # ===================================================================== #
    _header(ws_var, f, 'Variaciones del IBC frente al mes anterior', ds,
            'IBC normalizado a 30 días. Una variación sin VSP, VST ni novedad es un foco típico de fiscalización UGPP.')
    vcols = ['Contrato', 'Empleado', 'Planilla anterior', 'IBC anterior', 'Días anterior', 'IBC anterior (30 días)',
             'IBC actual', 'Días actual', 'IBC actual (30 días)', 'Variación %', 'Salario anterior', 'Salario actual',
             'VSP', 'VST', 'ING/RET', 'Novedades', 'Sustento', 'Sugerencia']
    vw = [15, 30, 16, 13, 7, 13, 13, 7, 13, 9, 13, 13, 5, 5, 7, 9, 26, 50]
    for i, h in enumerate(vcols):
        ws_var.write(4, i, h, f['h'])
        ws_var.set_column(i, i, vw[i])
    ws_var.set_row(4, 30)
    r = 5
    thr = ds['params'].get('variation_threshold', 0.10)
    for cid in sorted(contracts, key=lambda x: contracts[x]['employee'] or ''):
        c = contracts[cid]
        ls = [l for l in lines if l['contract_id'] == cid]
        if not ls:
            continue
        prev = c.get('previous') or {}
        main = next((l for l in ls if l['main']), ls[0])
        R = r + 1
        ws_var.write(r, 0, c['name'], f['txt'])
        ws_var.write(r, 1, c['employee'], f['txt'])
        ws_var.write(r, 2, prev.get('form') or 'Sin planilla anterior', f['txt'])
        ws_var.write_number(r, 3, prev.get('ibc') or 0, f['money'])
        ws_var.write_number(r, 4, prev.get('days') or 0, f['int'])
        ws_var.write_formula(r, 5, '=IF(E{0}=0,0,D{0}/E{0}*30)'.format(R), blue)
        ws_var.write_number(r, 6, sum(l['eps_ibc'] or 0 for l in ls), f['money'])
        ws_var.write_number(r, 7, sum(l['eps_days'] or 0 for l in ls), f['int'])
        ws_var.write_formula(r, 8, '=IF(H{0}=0,0,G{0}/H{0}*30)'.format(R), blue)
        ws_var.write_formula(r, 9, '=IF(F{0}=0,"",I{0}/F{0}-1)'.format(R), f['pct'])
        ws_var.write_number(r, 10, prev.get('wage') or 0, f['money'])
        ws_var.write_number(r, 11, main.get('wage') or 0, f['money'])
        ws_var.write(r, 12, 'X' if main.get('vsp') else '', f['center'])
        ws_var.write(r, 13, 'X' if main.get('vst') else '', f['center'])
        ws_var.write(r, 14, ('ING ' if main.get('ing') == 'X' else '') + ('RET' if main.get('ret') == 'X' else ''), f['center'])
        nov = len([l for l in ls if not l['main']])
        ws_var.write_number(r, 15, nov, f['int'])
        ws_var.write_formula(r, 16, '=IF(J{0}="","Sin comparación",IF(ABS(J{0})<={1},"Variación menor al umbral",'
                                    'IF(OR(M{0}="X",N{0}="X",O{0}<>"",P{0}>0),"Sustentada por novedad","NO SUSTENTADA")))'.format(R, thr), f['txt'])
        ws_var.write_formula(r, 17, '=IF(Q{0}="NO SUSTENTADA","Validar conceptos de nómina; marcar VSP (cambio salarial) o VST (variables); si no hay causa, corregir el IBC","")'.format(R), f['wrap'])
        r += 1
    if r > 5:
        ws_var.conditional_format(5, 16, r - 1, 16, {'type': 'cell', 'criteria': '==', 'value': '"NO SUSTENTADA"', 'format': f['cf_red']})
        ws_var.conditional_format(5, 9, r - 1, 9, {'type': 'cell', 'criteria': 'not between', 'minimum': -thr, 'maximum': thr, 'format': f['cf_yel']})
        ws_var.autofilter(4, 0, r - 1, len(vcols) - 1)
    ws_var.freeze_panes(5, 2)

    # ===================================================================== #
    # POR ADMINISTRADORA
    # ===================================================================== #
    _header(ws_adm, f, 'Totales por administradora', ds,
            'Úselo para conciliar contra el resumen del operador de información y contra las cuentas por pagar contables.')
    acols = ['Subsistema', 'Código administradora', 'Administradora', 'Cotizantes', 'Días', 'IBC', 'Cotización',
             'FSP', 'Voluntarios', 'Total a pagar']
    aw = [12, 12, 36, 10, 8, 15, 14, 12, 12, 15]
    for i, h in enumerate(acols):
        ws_adm.write(4, i, h, f['h'])
        ws_adm.set_column(i, i, aw[i])
    groups = {}
    for l in lines:
        c = contracts[l['contract_id']]
        for sub, code_f, days_f, ibc_f, cot_f, name_k in (
                ('Pensión', 'afp_code', 'pens_days', 'pens_ibc', 'pens_cot', 'afp_name'),
                ('Salud', 'eps_code', 'eps_days', 'eps_ibc', 'eps_cot', 'eps_name'),
                ('Riesgos', 'arl_code', 'arl_days', 'arl_ibc', 'arl_cot', 'arl_name'),
                ('CCF', 'ccf_code', 'ccf_days', 'ccf_ibc', 'ccf_cot', 'ccf_name'),
                ('SENA', None, 'eps_days', 'other_ibc', 'sena_cot', None),
                ('ICBF', None, 'eps_days', 'other_ibc', 'icbf_cot', None)):
            if not (l.get(cot_f) or 0) and sub in ('SENA', 'ICBF', 'Riesgos', 'CCF'):
                continue
            key = (sub, l.get(code_f) if code_f else sub)
            g = groups.setdefault(key, dict(name=(c.get(name_k) if name_k else sub), emps=set(), days=0, ibc=0, cot=0, fsp=0, vol=0))
            g['emps'].add(l['contract_id'])
            g['days'] += l.get(days_f) or 0
            g['ibc'] += l.get(ibc_f) or 0
            g['cot'] += l.get(cot_f) or 0
            if sub == 'Pensión':
                g['fsp'] += (l['fsol'] or 0) + (l['fsub'] or 0)
                g['vol'] += l['ap_vol_contributor'] or 0
    r = 5
    order = {'Pensión': 0, 'Salud': 1, 'Riesgos': 2, 'CCF': 3, 'SENA': 4, 'ICBF': 5}
    for key in sorted(groups, key=lambda k: (order[k[0]], str(k[1]))):
        g = groups[key]
        ws_adm.write(r, 0, key[0], f['txt'])
        ws_adm.write(r, 1, key[1] or 'SIN CÓDIGO', f['center'] if key[1] else f['err'])
        ws_adm.write(r, 2, g['name'] or '', f['txt'])
        ws_adm.write_number(r, 3, len(g['emps']), f['int'])
        ws_adm.write_number(r, 4, g['days'], f['int'])
        ws_adm.write_number(r, 5, g['ibc'], f['money'])
        ws_adm.write_number(r, 6, g['cot'], f['money'])
        ws_adm.write_number(r, 7, g['fsp'], f['money'])
        ws_adm.write_number(r, 8, g['vol'], f['money'])
        ws_adm.write_formula(r, 9, '=G%d+H%d+I%d' % (r + 1, r + 1, r + 1), blue)
        r += 1
    if r > 5:
        ws_adm.write(r, 0, 'TOTAL', f['bold'])
        for j in (6, 7, 8, 9):
            col = xl_col_to_name(j)
            ws_adm.write_formula(r, j, '=SUM(%s6:%s%d)' % (col, col, r), f['money_b'])
    adm_total_cell = "'Por administradora'!J%d" % (r + 1)

    # ===================================================================== #
    # NORMATIVA Y PARÁMETROS
    # ===================================================================== #
    _header(ws_norm, f, 'Normativa, parámetros y reglas aplicadas', ds)
    ws_norm.set_column(0, 0, 14)
    ws_norm.set_column(1, 1, 55)
    ws_norm.set_column(2, 2, 12)
    ws_norm.set_column(3, 3, 80)
    ws_norm.set_column(4, 4, 10)
    p = ds['params']
    rows = [
        ('SMMLV', smmlv), ('1 SMMLV diario', smmlv / 30.0), ('10 SMMLV (exoneración)', 10 * smmlv),
        ('13 SMMLV (mínimo integral)', 13 * smmlv), ('25 SMMLV (tope IBC)', 25 * smmlv), ('4 SMMLV (inicio FSP)', 4 * smmlv),
        ('Tarifa pensión empleador %', p['pen_rate_employer']), ('Tarifa pensión trabajador %', p['pen_rate_employee']),
        ('Tarifa salud empleador %', p['eps_rate_employer']), ('Tarifa salud trabajador %', p['eps_rate_employee']),
        ('Tolerancia IBC ($)', p.get('tolerance_ibc')), ('Tolerancia cotizaciones ($)', p.get('tolerance_cot')),
        ('Umbral variación', '%.0f %%' % (p.get('variation_threshold', 0.1) * 100)),
        ('Reforma laboral aplicada', 'Sí' if p.get('labor_reform') else 'No'),
        ('Reforma pensional aplicada', 'Sí' if p.get('pension_reform') else 'No'),
    ]
    ws_norm.write(4, 0, 'Parámetro', f['h'])
    ws_norm.merge_range(4, 1, 4, 2, 'Valor', f['h'])
    r = 5
    for k, v in rows:
        ws_norm.write(r, 0, '', f['txt'])
        ws_norm.write(r, 1, k, f['txt'])
        if isinstance(v, (int, float)):
            ws_norm.write_number(r, 2, v, f['money'])
        else:
            ws_norm.write(r, 2, v if v is not None else '', f['center'])
        r += 1
    r += 1
    ws_norm.write(r, 1, 'Políticas de nómina vigentes (Ajustes › Políticas de nómina)', f['band'])
    r += 1
    for k, v in sorted((p.get('policies') or {}).items()):
        ws_norm.write(r, 1, k.replace('hr_payroll_co.', ''), f['txt'])
        ws_norm.write(r, 2, 'Sí' if v is True else ('No' if v is False else v), f['center'])
        r += 1
    r += 1
    ws_norm.write(r, 1, 'Riesgos laborales – Decreto 1772/1994 art. 13', f['band'])
    r += 1
    ws_norm.write_row(r, 1, ['Clase', 'Mínimo / Inicial / Máximo %'], f['h'])
    r += 1
    for k, (a, b, c_) in sorted((p.get('arl_table') or ARL_TABLE).items()):
        ws_norm.write(r, 1, 'Clase %s' % k, f['txt'])
        ws_norm.write(r, 2, '%.3f / %.3f / %.3f' % (a, b, c_), f['center'])
        r += 1
    r += 1
    ws_norm.write(r, 1, 'Fondo de Solidaridad Pensional – Ley 797/2003 art. 8', f['band'])
    r += 1
    for lo, hi, rate in (p.get('fsp_table') or FSP_LEGAL):
        ws_norm.write(r, 1, 'Desde %s hasta %s SMMLV' % (lo, hi if hi else 'en adelante'), f['txt'])
        ws_norm.write(r, 2, '%.1f %%' % rate, f['center'])
        r += 1
    r += 1
    ws_norm.write(r, 0, 'Regla', f['h'])
    ws_norm.write(r, 1, 'Validación', f['h'])
    ws_norm.write(r, 2, 'Severidad', f['h'])
    ws_norm.write(r, 3, 'Descripción y norma', f['h'])
    ws_norm.write(r, 4, 'Hallazgos', f['h'])
    r += 1
    count_by_rule = {}
    for fd in findings:
        count_by_rule[fd['rule_code']] = count_by_rule.get(fd['rule_code'], 0) + 1
    norms_db = ds.get('norms') or NORMS
    rules_cfg = ds.get('rules_config') or {}
    for code in sorted(RULES):
        name, sev, norms, desc = RULES[code]
        sev = (rules_cfg.get(code) or {}).get('severity') or sev
        ws_norm.write(r, 0, code, f['center'])
        ws_norm.write(r, 1, name, f['wrap'])
        ws_norm.write(r, 2, SEV_LABEL[sev], {'error': f['err'], 'warning': f['warn']}.get(sev, f['info']))
        ntext = (rules_cfg.get(code) or {}).get('norm_text') or '; '.join(norms_db.get(n, n) for n in norms)
        ws_norm.write(r, 3, desc + '\n' + ntext, f['wrap'])
        ws_norm.write_number(r, 4, count_by_rule.get(code, 0), f['int'])
        r += 1

    # ===================================================================== #
    # ANÁLISIS IA
    # ===================================================================== #
    if ws_ai:
        _header(ws_ai, f, 'Análisis del asistente de IA', ds,
                'Proveedor: %s · Modelo: %s · Fecha: %s. El análisis de IA es una ayuda: valide cada sugerencia antes de corregir.'
                % (ai.get('provider') or '', ai.get('model') or '', ai.get('date') or ''))
        ws_ai.set_column(0, 0, 140)
        fmt = wb.add_format({'font_name': 'Calibri', 'font_size': 11, 'text_wrap': True, 'valign': 'top'})
        txt = ai.get('summary') or ''
        r = 4
        for para in txt.split('\n'):
            ws_ai.write(r, 0, para, fmt)
            ws_ai.set_row(r, max(15, 15 * (len(para) // 150 + 1)))
            r += 1

    # ===================================================================== #
    # RESUMEN (al final para referenciar totales)
    # ===================================================================== #
    ws = ws_sum
    ws.set_column(0, 0, 3)
    ws.set_column(1, 1, 64)
    ws.set_column(2, 6, 17)
    ws.write(0, 1, 'Revisión de la planilla de seguridad social (PILA)', f['title'])
    form = ds['form']
    info = [('Planilla', form['name']), ('Compañía', form['company']), ('NIT', form.get('nit') or ''),
            ('Periodo', form['period']), ('Estado', form.get('state_label') or form.get('state')),
            ('Grupo de contrato', form.get('group') or 'Todos'), ('Sucursal', form.get('branch') or ''),
            ('Cotizantes', len({l['contract_id'] for l in lines})), ('Líneas', len(lines)),
            ('SMMLV', smmlv), ('Fecha de revisión', ds.get('generated_at') or ''), ('Generado por', ds.get('user') or '')]
    r = 2
    for k, v in info:
        ws.write(r, 1, k, f['bold'])
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            ws.write_number(r, 2, v, f['money'] if v > 1000 else f['int'])
        else:
            ws.write(r, 2, str(v), f['txt'])
        r += 1
    # KPIs
    n_err = len([x for x in findings if x['severity'] == 'error'])
    n_warn = len([x for x in findings if x['severity'] == 'warning'])
    n_info = len([x for x in findings if x['severity'] == 'info'])
    ws.write(2, 4, 'Errores', f['k_lbl'])
    ws.write(2, 5, 'Advertencias', f['k_lbl'])
    ws.write(2, 6, 'Informativos', f['k_lbl'])
    ws.write_number(3, 4, n_err, f['k_err'])
    ws.write_number(3, 5, n_warn, f['k_warn'])
    ws.write_number(3, 6, n_info, f['k_info'])
    ws.set_row(3, 34)
    verdict = ('NO PRESENTAR: corrija los errores antes de generar el archivo' if n_err else
               ('PRESENTAR CON REVISIÓN: valide las advertencias' if n_warn else 'LISTA PARA PRESENTAR'))
    vfmt = wb.add_format({'bold': True, 'font_size': 12, 'align': 'center', 'valign': 'vcenter', 'text_wrap': True, 'border': 1,
                          'bg_color': C_ERR if n_err else (C_WARN if n_warn else C_OK)})
    ws.merge_range(5, 4, 7, 6, verdict, vfmt)

    r += 1
    ws.write(r, 1, 'Totales por subsistema', f['h'])
    ws.write(r, 2, 'Planilla', f['h'])
    ws.write(r, 3, 'Recalculado', f['h'])
    ws.write(r, 4, 'Diferencia', f['h'])
    ws.write(r, 5, 'Descuento nómina', f['h'])
    ws.write(r, 6, 'Aporte trabajador PILA', f['h'])
    r += 1
    first_tot = r
    totals = [
        ('Pensión (cotización obligatoria)', 'pens_cot', '__r_pens'),
        ('Fondo de Solidaridad – solidaridad', 'fsol', None),
        ('Fondo de Solidaridad – subsistencia', 'fsub', None),
        ('Aportes voluntarios afiliado', 'ap_vol_contributor', None),
        ('Salud', 'eps_cot', '__r_eps'),
        ('Riesgos laborales', 'arl_cot', '__r_arl'),
        ('Caja de compensación', 'ccf_cot', '__r_ccf'),
        ('SENA', 'sena_cot', '__r_sena'),
        ('ICBF', 'icbf_cot', '__r_icbf'),
    ]
    ded_tot = {}
    for c in contracts.values():
        for k, v in ((c.get('payroll') or {}).get('deductions') or {}).items():
            ded_tot[k] = ded_tot.get(k, 0) + abs(v or 0)
    pee = sum(a['pee'] for a in agg.values())
    eee = sum(a['eee'] for a in agg.values())
    for label, k, rk in totals:
        ws.write(r, 1, label, f['txt'])
        ws.write_formula(r, 2, '=' + det_sum(k), f['money'])
        if rk:
            ws.write_formula(r, 3, '=' + det_sum(rk), f['money'])
            ws.write_formula(r, 4, '=C%d-D%d' % (r + 1, r + 1), f['money'])
        else:
            ws.write(r, 3, '', f['txt'])
            ws.write(r, 4, '', f['txt'])
        if k == 'pens_cot':
            ws.write_number(r, 5, ded_tot.get('DED_PENS', 0) + ded_tot.get('DED_PENS_PUBLIC', 0) + ded_tot.get('DED_PENS_ACCAI', 0), f['money'])
            ws.write_number(r, 6, round(pee), f['money'])
        elif k == 'eps_cot':
            ws.write_number(r, 5, ded_tot.get('DED_EPS', 0), f['money'])
            ws.write_number(r, 6, round(eee), f['money'])
        elif k == 'fsol':
            ws.write_number(r, 5, ded_tot.get('FOND_SOL', 0), f['money'])
            ws.write_formula(r, 6, '=C%d' % (r + 1), f['money'])
        elif k == 'fsub':
            ws.write_number(r, 5, ded_tot.get('FOND_SUB', 0), f['money'])
            ws.write_formula(r, 6, '=C%d' % (r + 1), f['money'])
        else:
            ws.write(r, 5, '', f['txt'])
            ws.write(r, 6, '', f['txt'])
        r += 1
    ws.write(r, 1, 'TOTAL A PAGAR', f['bold'])
    ws.write_formula(r, 2, '=SUM(C%d:C%d)' % (first_tot + 1, r), f['money_b'])
    ws.write_formula(r, 3, '=%s' % adm_total_cell, f['money_b'])
    ws.write(r, 4, '← Control: total por administradora', f['subtitle'])
    ws.conditional_format(first_tot, 4, r - 1, 4, {'type': 'cell', 'criteria': '!=', 'value': 0, 'format': f['cf_red']})
    r += 2

    ws.write(r, 1, 'Hallazgos por regla', f['h'])
    ws.write(r, 2, 'Severidad', f['h'])
    ws.write(r, 3, 'Cantidad', f['h'])
    ws.write(r, 4, 'Empleados', f['h'])
    r += 1
    rule_stats = {}
    for fd in findings:
        # Los hallazgos de IA no tienen regla: se agrupan por severidad para no mezclar errores con informativos
        key = (fd['rule_code'], fd['severity']) if fd.get('source') == 'ai' else fd['rule_code']
        s = rule_stats.setdefault(key, {'n': 0, 'emps': set(), 'sev': fd['severity'], 'code': fd['rule_code'],
                                        'title': 'Sugerencias del asistente' if fd.get('source') == 'ai' else fd['title']})
        s['n'] += 1
        if fd.get('contract_id'):
            s['emps'].add(fd['contract_id'])
    for code in sorted(rule_stats, key=lambda c: (SEVERITY_ORDER.get(rule_stats[c]['sev'], 9), -rule_stats[c]['n'])):
        s = rule_stats[code]
        ws.write(r, 1, '%s · %s' % (s['code'], s['title']), f['txt'])
        ws.write(r, 2, SEV_LABEL.get(s['sev'], s['sev']), {'error': f['err'], 'warning': f['warn']}.get(s['sev'], f['info']))
        ws.write_number(r, 3, s['n'], f['int'])
        ws.write_number(r, 4, len(s['emps']), f['int'])
        r += 1
    if not rule_stats:
        ws.write(r, 1, 'Sin hallazgos', f['ok'])
        r += 1
    r += 1
    ws.write(r, 1, 'Empleados con más hallazgos', f['h'])
    ws.write(r, 2, 'Errores', f['h'])
    ws.write(r, 3, 'Advertencias', f['h'])
    ws.write(r, 4, 'Reglas', f['h'])
    r += 1
    top = sorted(by_contract.items(), key=lambda kv: (-len([x for x in kv[1] if x['severity'] == 'error']), -len(kv[1])))[:15]
    for cid, fs in top:
        c = contracts.get(cid) or {}
        ws.write(r, 1, c.get('employee') or str(cid), f['txt'])
        ws.write_number(r, 2, len([x for x in fs if x['severity'] == 'error']), f['int'])
        ws.write_number(r, 3, len([x for x in fs if x['severity'] == 'warning']), f['int'])
        ws.write(r, 4, ', '.join(sorted({x['rule_code'] for x in fs})), f['txt'])
        r += 1
    r += 1
    ws.write(r, 1, 'Recomendaciones antes de pagar la planilla', f['h'])
    ws.merge_range(r, 2, r, 6, '', f['h'])
    r += 1
    recs = []
    if n_err:
        recs.append('Corrija los %d errores (hoja Hallazgos, filtro "Error") y vuelva a calcular la planilla.' % n_err)
    if any(x['rule_code'] in ('F03', 'F04') for x in findings):
        recs.append('Cierre las nóminas del periodo y recalcule: la PILA toma valores que todavía pueden cambiar.')
    if any(x['rule_code'] == 'F01' for x in findings):
        recs.append('Incluya los contratos omitidos: la omisión es la conducta con mayor sanción UGPP.')
    if any(x['rule_code'] in ('I03', 'N05') for x in findings):
        recs.append('Revise la categoría salarial/no salarial de los conceptos (hoja Conceptos de nómina) y la regla del 40 %.')
    if any(x['rule_code'] in ('C02', 'C03', 'C04') for x in findings):
        recs.append('Ajuste los descuentos al trabajador en la próxima nómina donde no cuadran con la planilla (hoja Cruce nómina vs PILA).')
    if any(x['rule_code'] == 'I09' for x in findings):
        recs.append('Documente el soporte de las variaciones no sustentadas (hoja Variaciones).')
    recs += [
        'Concilie el total por administradora con el resumen del operador de información antes de pagar.',
        'Verifique que el archivo plano se genere después de la última corrección (botón "Generar archivo").',
        'Conserve este Excel como papel de trabajo de la revisión del periodo.',
    ]
    for t in recs:
        ws.merge_range(r, 1, r, 6, '• ' + t, f['wrap'])
        ws.set_row(r, 28)
        r += 1
    if ai.get('summary'):
        r += 1
        ws.merge_range(r, 1, r, 6, 'Conclusión del asistente de IA (detalle en la hoja "Análisis IA")', f['h'])
        r += 1
        short = ai['summary'][:1500]
        ws.merge_range(r, 1, r + 7, 6, short, f['wrap'])
    ws.activate()
    ws.set_first_sheet()
    for sheet in (ws_sum, ws_find, ws_det, ws_base, ws_cross, ws_conc, ws_nov, ws_var, ws_adm, ws_norm):
        sheet.set_landscape()
        sheet.set_paper(9)
        sheet.fit_to_pages(1, 0)
        sheet.hide_gridlines(2)
    ws_sum.set_tab_color(C_HEAD)
    ws_find.set_tab_color('#C0392B')
    if ws_ai:
        ws_ai.set_tab_color('#7B4397')
    return book.close()
