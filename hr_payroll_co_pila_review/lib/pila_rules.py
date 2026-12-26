# -*- coding: utf-8 -*-
"""
Motor de reglas de revisión de la PILA (planilla tipo E, empleados dependientes).

Librería pura: no importa Odoo. Recibe un ``dataset`` (diccionario armado por
``hr.pila.review.engine``) y devuelve una lista de hallazgos (diccionarios).

Cada hallazgo:
    {
        'rule_code', 'severity' ('error'|'warning'|'info'), 'contract_id',
        'line_id', 'title', 'message', 'suggestion', 'norm', 'field_name',
        'current_value', 'expected_value', 'difference',
        'apply_field', 'apply_value'   # sugerencia aplicable automáticamente
    }
"""
import math
from datetime import date, timedelta

# --------------------------------------------------------------------------- #
# Catálogo normativo
# --------------------------------------------------------------------------- #
NORMS = {
    'RES2388': 'Res. 2388 de 2016 (MinSalud) y modificatorias – Anexo técnico 2 PILA',
    'L100_18': 'Ley 100 de 1993, art. 18 (IBC pensión: mínimo 1 SMMLV, máximo 25 SMMLV)',
    'L100_204': 'Ley 100 de 1993, art. 204 (cotización salud 12,5 %)',
    'L797_5': 'Ley 797 de 2003, art. 5 (tope 25 SMMLV)',
    'L797_7': 'Ley 797 de 2003, art. 7 (cotización pensión 16 %)',
    'L797_8': 'Ley 797 de 2003, art. 8 (Fondo de Solidaridad Pensional)',
    'L1393_30': 'Ley 1393 de 2010, art. 30 (pagos no salariales > 40 % integran el IBC)',
    'ET114_1': 'Estatuto Tributario, art. 114-1 (exoneración salud empleador, SENA e ICBF < 10 SMMLV)',
    'CST132': 'CST, art. 132 (salario integral ≥ 13 SMMLV; base de aportes 70 %)',
    'L789_49': 'Ley 789 de 2002, art. 49 (IBC salario integral 70 %)',
    'D1072_RL': 'Decreto 1072 de 2015, Libro 2, Parte 2, Título 4 (Sistema General de Riesgos Laborales)',
    'D1772': 'Decreto 1772 de 1994, art. 13 (tabla de cotizaciones mínimas y máximas por clase de riesgo)',
    'D2090': 'Decreto 2090 de 2003, art. 5 (actividades de alto riesgo: +10 puntos en pensión)',
    'D1990': 'Decreto 1990 de 2016 (compilado en el Decreto 780 de 2016): IBC al peso superior y cotización al múltiplo de 100 superior',
    'D780': 'Decreto 780 de 2016 (Único Reglamentario Sector Salud), Parte 2, Título 1',
    'L21_17': 'Ley 21 de 1982, art. 17 (nómina mensual de salarios base de parafiscales, incluye vacaciones)',
    'D1406_70': 'Decreto 1406 de 1999, art. 70 (IBC en vacaciones y licencias remuneradas: salario del mes anterior)',
    'D1406_71': 'Decreto 1406 de 1999, art. 71 (aportes durante licencias no remuneradas y suspensiones)',
    'UGPP': 'Ley 100 de 1993, art. 22 (obligación del empleador); Ley 1607 de 2012, art. 179, modificado por la Ley 1819 de 2016, art. 314 (sanciones UGPP por omisión e inexactitud)',
    'L2466': 'Ley 2466 de 2025 (reforma laboral) – contrato de aprendizaje',
    'L2381': 'Ley 2381 de 2024 (reforma pensional) – pilares y ACCAI, según su entrada en vigencia',
    'CST_VAC': 'CST, arts. 186 y ss. (vacaciones)',
    'L2101': 'Ley 2101 de 2021 (reducción gradual de la jornada máxima legal: 42 h semanales desde el 15/07/2026)',
    'L89_1': 'Ley 89 de 1988, art. 1 (aporte al ICBF 3 % de la nómina mensual de salarios)',
}

# Tabla legal de riesgos laborales (Decreto 1772/1994, art. 13): (mínimo, inicial, máximo) en %
ARL_TABLE = {
    '1': (0.348, 0.522, 0.696),
    '2': (0.435, 1.044, 1.653),
    '3': (0.783, 2.436, 4.089),
    '4': (2.553, 4.350, 6.147),
    '5': (3.219, 6.960, 8.700),
}

# Fondo de Solidaridad Pensional (Ley 797/2003, art. 8): (desde SMMLV, hasta SMMLV, % total)
FSP_LEGAL = [
    (4, 16, 1.0),
    (16, 17, 1.2),
    (17, 18, 1.4),
    (18, 19, 1.6),
    (19, 20, 1.8),
    (20, None, 2.0),
]

RULES = {
    # ------------------------------ Planilla ------------------------------ #
    'F01': ('Contrato con nómina pagada que no está en ninguna planilla', 'error', ['UGPP', 'RES2388'],
            'Omisión de afiliación/aportes: el trabajador recibió pagos en el periodo y no se reporta.'),
    'F02': ('Contrato cargado sin líneas de planilla', 'error', ['RES2388'],
            'El contrato está en la pestaña Contratos pero no tiene detalle calculado.'),
    'F03': ('Nóminas del periodo no pagadas (borrador)', 'warning', ['RES2388'],
            'La planilla toma devengos del periodo; si la nómina no está cerrada los valores pueden cambiar.'),
    'F04': ('Nómina modificada después de calcular la planilla', 'warning', ['RES2388'],
            'Hay nóminas con fecha de modificación posterior al cálculo de la PILA.'),
    'F05': ('Tabla del Fondo de Solidaridad configurada distinta a la ley', 'warning', ['L797_8'],
            'La variable económica FSOL/FSUB no coincide con los rangos legales.'),
    'F06': ('Empleado con más de un contrato en la planilla', 'info', ['RES2388'],
            'Verificar que no se dupliquen días ni IBC.'),
    'F07': ('No existe planilla del mes anterior para comparar', 'info', ['UGPP'],
            'Sin la planilla anterior no se pueden validar variaciones.'),
    # ------------------------------ Días ---------------------------------- #
    'D01': ('Días cotizados no cuadran con los días del periodo', 'error', ['RES2388'],
            'La suma de días de todas las líneas del contrato debe ser igual a los días laborados del mes (base 30).'),
    'D02': ('Días cotizados superiores a 30', 'error', ['RES2388'],
            'Ningún subsistema puede tener más de 30 días por cotizante.'),
    'D03': ('Días de pensión distintos a días de salud sin causa', 'warning', ['RES2388'],
            'Solo pensionados, aprendices o subtipos exceptuados tienen días distintos.'),
    'D04': ('Horas laboradas inconsistentes con los días', 'info', ['RES2388', 'L2101'],
            'Campo informativo; debe guardar proporción con los días y la jornada vigente.'),
    # ------------------------------ IBC ----------------------------------- #
    'I01': ('IBC inferior al mínimo proporcional', 'error', ['L100_18', 'D780'],
            'El IBC no puede ser inferior a 1 SMMLV proporcional a los días cotizados.'),
    'I02': ('IBC superior a 25 SMMLV', 'error', ['L797_5'],
            'El IBC tiene como tope 25 SMMLV.'),
    'I03': ('IBC de la línea principal no coincide con la nómina (regla del 40 %)', 'error', ['L1393_30', 'UGPP'],
            'Se recalcula el IBC desde los conceptos salariales y no salariales de la nómina.'),
    'I04': ('IBC distinto entre pensión, salud y riesgos', 'warning', ['RES2388'],
            'Para un dependiente el IBC de pensión, salud y ARL debe ser el mismo.'),
    'I05': ('IBC de incapacidad/licencia distinto al valor reconocido', 'warning', ['D780', 'RES2388'],
            'En incapacidades y licencias el IBC es el valor de la prestación reconocida (mínimo SMMLV proporcional).'),
    'I06': ('IBC de vacaciones/licencia remunerada distinto al IBC del mes anterior', 'warning', ['D1406_70'],
            'En vacaciones y licencias remuneradas el IBC de salud y pensión es el del mes anterior.'),
    'I07': ('IBC con decimales (debe ir al peso superior)', 'warning', ['D1990'],
            'El IBC se aproxima al peso superior.'),
    'I08': ('IBC de CCF/parafiscales no cuadra con los pagos salariales', 'warning', ['L21_17', 'CST132'],
            'La base de CCF, SENA e ICBF es la nómina salarial del mes (70 % en integral).'),
    'I09': ('Variación del IBC frente al mes anterior sin sustento', 'warning', ['UGPP', 'RES2388'],
            'Cambio importante del IBC sin VSP, VST, ingreso, retiro ni novedad que lo explique.'),
    # ------------------------------ Tarifas ------------------------------- #
    'T01': ('Tarifa de pensión incorrecta', 'error', ['L797_7', 'D2090', 'D1406_71'],
            '16 % general, 26 % alto riesgo, solo aporte del empleador en SLN, 0 % pensionados.'),
    'T02': ('Tarifa de salud incorrecta', 'error', ['L100_204', 'ET114_1'],
            '12,5 % general, 4 % exonerado, 0 % en licencia no remunerada.'),
    'T03': ('Tarifa de riesgos laborales fuera de la tabla de la clase', 'error', ['D1772', 'D1072_RL'],
            'La tarifa ARL debe estar dentro del rango legal de la clase de riesgo.'),
    'T04': ('Tarifa ARL en línea de ausencia', 'warning', ['RES2388', 'D1072_RL'],
            'En incapacidades, licencias y vacaciones no se cotiza a riesgos laborales.'),
    'T05': ('Tarifa de caja de compensación incorrecta', 'error', ['L21_17'],
            'CCF 4 % sobre la nómina salarial; 0 % para aprendices.'),
    'T06': ('Indicador de exoneración inconsistente', 'error', ['ET114_1'],
            'Exonerado solo si devenga menos de 10 SMMLV y no es salario integral.'),
    'T07': ('Tarifas SENA/ICBF inconsistentes con la exoneración', 'error', ['ET114_1', 'L21_17', 'L89_1'],
            'SENA 2 % e ICBF 3 % solo para no exonerados.'),
    'T08': ('Fondo de Solidaridad Pensional mal calculado', 'error', ['L797_8'],
            'FSP desde 4 SMMLV: 1 % y escalonado hasta 2 % desde 16 SMMLV.'),
    'T09': ('Exoneración en zona gris según el criterio de medición', 'info', ['ET114_1'],
            'El resultado cambia si se mide sobre el IBC o sobre el total devengado.'),
    # ------------------------------ Cotizaciones -------------------------- #
    'C01': ('Cotización mal calculada o mal redondeada', 'error', ['D1990'],
            'Cotización = IBC × tarifa, aproximada al múltiplo de 100 superior.'),
    'C02': ('Descuento de pensión en nómina no cuadra con la planilla', 'warning', ['L797_7'],
            'El 4 % descontado al trabajador debe corresponder al IBC reportado.'),
    'C03': ('Descuento de salud en nómina no cuadra con la planilla', 'warning', ['L100_204'],
            'El 4 % descontado al trabajador debe corresponder al IBC reportado.'),
    'C04': ('Fondo de Solidaridad descontado en nómina no cuadra con la planilla', 'warning', ['L797_8'],
            'Lo descontado por FSP debe coincidir con lo reportado.'),
    'C05': ('Total aportes de pensión inconsistente', 'error', ['RES2388'],
            'Aportes totales = cotización obligatoria + aportes voluntarios.'),
    # ------------------------------ Novedades ----------------------------- #
    'N01': ('Ingreso no reportado o mal reportado', 'error', ['RES2388', 'UGPP'],
            'ING = X en el mes de la fecha de inicio del contrato.'),
    'N02': ('Retiro no reportado o mal reportado', 'error', ['RES2388', 'UGPP'],
            'RET = X en el mes de la fecha de liquidación.'),
    'N03': ('Variación permanente de salario (VSP) no reportada', 'error', ['RES2388'],
            'Hubo cambio de salario en el mes y no se marcó VSP.'),
    'N04': ('VSP marcada sin cambio de salario', 'warning', ['RES2388'],
            'No hay registro de cambio salarial en el periodo.'),
    'N05': ('Variación transitoria de salario (VST) no reportada', 'warning', ['RES2388'],
            'Hay devengos variables (horas extra, recargos, comisiones, bonificaciones salariales) sin VST.'),
    'N06': ('VST marcada sin devengos variables', 'warning', ['RES2388'],
            'No hay devengos variables en la nómina del periodo.'),
    'N07': ('Ausencia de nómina sin novedad en la planilla', 'error', ['RES2388', 'UGPP'],
            'Cada incapacidad, licencia o vacación del periodo debe tener su línea con el indicador.'),
    'N08': ('Días de la novedad distintos a los días de la ausencia', 'warning', ['RES2388'],
            'Los días reportados en la línea de novedad deben coincidir con la ausencia registrada.'),
    'N09': ('Fechas de novedad faltantes o fuera del periodo', 'warning', ['RES2388'],
            'Las novedades exigen fecha de inicio y fin dentro del periodo.'),
    'N10': ('Tipo de salario inconsistente', 'warning', ['RES2388', 'CST132'],
            'X integral, F fijo, V variable, vacío aprendiz.'),
    'N11': ('Salario básico de la planilla distinto al del contrato', 'warning', ['RES2388'],
            'El salario reportado debe ser el vigente a la fecha de corte.'),
    # ------------------------------ Afiliación ---------------------------- #
    'A01': ('Código de administradora faltante', 'error', ['RES2388'],
            'Con días cotizados debe existir código de AFP, EPS, CCF y ARL.'),
    'A02': ('Salario integral inferior a 13 SMMLV', 'error', ['CST132'],
            'El salario integral no puede ser inferior a 10 SMMLV más 30 % de factor prestacional.'),
    'A03': ('Subtipo de pensionado con aporte a pensión', 'error', ['RES2388'],
            'Pensionados y subtipos exceptuados no cotizan a pensión.'),
    'A04': ('Integral marcado como exonerado', 'error', ['ET114_1', 'CST132'],
            'Un salario integral supera 10 SMMLV, no aplica exoneración.'),
    'A05': ('Aprendiz con aportes parafiscales o pensión', 'warning', ['L2466', 'RES2388'],
            'Revisar la etapa (lectiva/productiva) y la vigencia de la reforma laboral.'),
}

SEVERITY_ORDER = {'error': 0, 'warning': 1, 'info': 2}
LEAVE_INDICATOR = {
    'SICKNESS': 'IGE', 'MAT_LIC': 'LMA', 'PAT_LIC': 'LMA', 'AT_EP': 'IRL',
    'NO_PAY': 'SLN', 'PAY': 'VAC-LR (L)', 'VAC': 'VAC-LR (X)',
}
COT_MAP = [
    # (campo cotización, campo IBC, campo tarifa, etiqueta)
    ('pens_cot', 'pens_ibc', 'pens_rate', 'Pensión'),
    ('eps_cot', 'eps_ibc', 'eps_rate', 'Salud'),
    ('arl_cot', 'arl_ibc', 'arl_rate', 'ARL'),
    ('ccf_cot', 'ccf_ibc', 'ccf_rate', 'CCF'),
    ('sena_cot', 'other_ibc', 'sena_rate', 'SENA'),
    ('icbf_cot', 'other_ibc', 'icbf_rate', 'ICBF'),
]


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #
def ceil100(value):
    """Aproxima al múltiplo de 100 superior (Decreto 1990 de 2016)."""
    value = round(value or 0.0, 2)
    if value <= 0:
        return 0.0
    return float(math.ceil(value / 100.0) * 100)


def ceil_peso(value):
    value = round(value or 0.0, 2)
    return float(math.ceil(value)) if value > 0 else 0.0


def money(v):
    try:
        return '$ {:,.0f}'.format(v or 0).replace(',', '.')
    except (TypeError, ValueError):
        return str(v)


def pct(v, decimals=3):
    return ('{:.%df} %%' % decimals).format((v or 0) * 100).replace('.', ',')


def fsp_legal_rate(ibc, smmlv, table=None):
    """Porcentaje total FSP (solidaridad + subsistencia) según la tabla normativa vigente."""
    if not smmlv:
        return 0.0
    base = (ibc or 0) / smmlv
    for low, high, rate in (table or FSP_LEGAL):
        if base >= low and (high is None or base < high):
            return rate
    return 0.0


def fsp_table_rate(table, ibc, smmlv):
    """Replica hr.concept._get_rate_from_table sobre la variable configurada."""
    if not table or not smmlv:
        return 0.0
    base = (ibc or 0) / smmlv
    for rule in table:
        lo, hi = rule.get('lower_limit'), rule.get('upper_limit')
        if lo is None and hi is None:
            continue
        if (lo is None or base >= lo) and (hi is None or base < hi):
            return rule.get('rate', 0) or 0
    return 0.0


def in_period(d, start, end):
    return bool(d) and start <= d <= end


def expected_days(contract, start, end):
    """Días base 30 del contrato dentro del periodo (misma lógica de hr_payroll_co)."""
    first = contract['date_start'].day if in_period(contract.get('date_start'), start, end) else 1
    first = min(first, 30)
    settle = contract.get('settlement_date')
    last = min(settle.day, 30) if in_period(settle, start, end) else 30
    if contract.get('date_start') and contract['date_start'] > end:
        return 0
    return max(last - first + 1, 0)


# --------------------------------------------------------------------------- #
# Motor
# --------------------------------------------------------------------------- #
class PilaReviewer(object):

    def __init__(self, dataset, rules_config=None):
        """
        rules_config: {code: {'active': bool, 'severity': str, 'tolerance': float}}
        """
        self.ds = dataset
        self.p = dataset['params']
        self.smmlv = self.p['smmlv']
        self.start = dataset['form']['start']
        self.end = dataset['form']['end']
        self.cfg = rules_config or {}
        # Parámetros normativos versionados (hr.pila.parameter); si no llegan se usan los de ley codificados
        self.norms = dataset.get('norms') or NORMS
        self.arl_table = self.p.get('arl_table') or ARL_TABLE
        self.fsp_table = self.p.get('fsp_table') or FSP_LEGAL
        self.k_exo = self.p.get('exo_limit_smmlv', 10)
        self.k_max = self.p.get('ibc_max_smmlv', 25)
        self.k_int_min = self.p.get('integral_min_smmlv', 13)
        self.k_int_factor = self.p.get('integral_factor', 0.7)
        self.k_nonsal = self.p.get('non_salary_limit', 0.4)
        self.k_high_risk = self.p.get('high_risk_extra', 0.10)
        self.k_ccf = self.p.get('ccf_rate', 0.04)
        self.k_sena = self.p.get('sena_rate', 0.02)
        self.k_icbf = self.p.get('icbf_rate', 0.03)
        self.findings = []
        self._d04 = []
        self.contract_calc = {}   # resultados intermedios para el Excel

    # ----------------------------------------------------------------- #
    def tol(self, code, default):
        t = (self.cfg.get(code) or {}).get('tolerance')
        return t if t else default

    def add(self, code, contract_id=None, line=None, message='', suggestion='',
            field_name=None, current=None, expected=None, apply_field=None,
            apply_value=None, severity=None):
        conf = self.cfg.get(code) or {}
        if conf.get('active') is False:
            return
        name, sev, norms, _desc = RULES[code]
        sev = conf.get('severity') or severity or sev
        # Sustento: normas vigentes asociadas a la regla en la base normativa de Odoo
        norm_text = conf.get('norm_text') or '; '.join(self.norms.get(n, n) for n in norms)
        norm_codes = conf.get('norm_codes') or list(norms)
        diff = None
        if isinstance(current, (int, float)) and isinstance(expected, (int, float)) \
                and not isinstance(current, bool) and not isinstance(expected, bool):
            diff = round(current - expected, 2)
        self.findings.append({
            'rule_code': code,
            'severity': sev,
            'contract_id': contract_id,
            'line_id': line['id'] if line else None,
            'title': name,
            'message': message,
            'suggestion': suggestion,
            'norm': norm_text,
            'norm_codes': norm_codes,
            'field_name': field_name,
            'current_value': current,
            'expected_value': expected,
            'difference': diff,
            'apply_field': apply_field,
            'apply_value': apply_value,
            'source': 'rule',
        })

    # ----------------------------------------------------------------- #
    def run(self):
        lines_by_contract = {}
        for ln in self.ds['lines']:
            lines_by_contract.setdefault(ln['contract_id'], []).append(ln)
        self.lines_by_contract = lines_by_contract
        self.check_form()
        for cid, contract in self.ds['contracts'].items():
            lines = lines_by_contract.get(cid, [])
            if not lines:
                if contract.get('in_form'):
                    self.add('F02', cid, message='El contrato %s (%s) está cargado en la planilla pero no tiene líneas.'
                             % (contract['name'], contract['employee']),
                             suggestion='Ejecute "Calcular" nuevamente o retire el contrato si no corresponde al periodo.')
                continue
            self.check_contract(contract, lines)
        # Horas: si el patrón es general se reporta una sola vez (evita ruido)
        if len(self._d04) > 3:
            self.add('D04', message='%d líneas con horas laboradas que no corresponden a %s horas/mes vigentes (ej.: %s).'
                     % (len(self._d04), self.p.get('hours_month') or 220,
                        ', '.join('%s días → %s h' % (l['eps_days'], l['w_hours']) for _c, l, _e in self._d04[:3])),
                     suggestion='La jornada máxima legal se redujo gradualmente (Ley 2101 de 2021). Ajuste el cálculo de horas '
                                'en hr_payroll_co (hoy usa 220/30) o la jornada de la compañía.')
        else:
            for cid, l, exp_h in self._d04:
                self.add('D04', cid, l, field_name='w_hours', current=l['w_hours'], expected=exp_h,
                         message='%s: %s horas reportadas para %s días.' % (self.ds['contracts'][cid]['employee'], l['w_hours'], l['eps_days']),
                         suggestion='Ajuste las horas según la jornada vigente.', apply_field='w_hours', apply_value=exp_h)
        self.findings.sort(key=lambda f: (SEVERITY_ORDER.get(f['severity'], 9), f['rule_code']))
        return self.findings

    # ----------------------------------------------------------------- #
    def check_form(self):
        ds = self.ds
        for om in ds.get('omitted_contracts', []):
            self.add('F01', om['contract_id'],
                     message='%s (contrato %s) tiene nóminas pagadas en el periodo por %s y no figura en ninguna planilla del periodo.'
                     % (om['employee'], om['name'], money(om.get('amount'))),
                     suggestion='Use "Cargar contratos" y recalcule, o elabore una planilla N/adicional. La omisión genera sanción UGPP.')
        for up in ds.get('unpaid_payslips', []):
            self.add('F03', up['contract_id'],
                     message='La nómina %s de %s está en estado "%s".' % (up['name'], up['employee'], up['state']),
                     suggestion='Cierre (pague) la nómina y vuelva a calcular la planilla antes de generar el archivo.')
        for md in ds.get('modified_after', []):
            self.add('F04', md['contract_id'],
                     message='La nómina %s de %s se modificó el %s, después del cálculo de la planilla (%s).'
                     % (md['name'], md['employee'], md['write_date'], md['computed_at']),
                     suggestion='Recalcule la planilla para que tome los valores actualizados.')
        # Tabla FSP configurada vs ley
        table = self.p.get('fsp_table_fsol')
        table_sub = self.p.get('fsp_table_fsub')
        if table is not None:
            bad = []
            for mult in (4, 10, 16, 16.5, 17.5, 18.5, 19.5, 21):
                ibc = mult * self.smmlv
                legal = fsp_legal_rate(ibc, self.smmlv, self.fsp_table)
                conf = fsp_table_rate(table, ibc, self.smmlv) + fsp_table_rate(table_sub or [], ibc, self.smmlv)
                if abs(legal - conf) > 0.001:
                    bad.append('%s SMMLV: ley %.1f %% vs configurado %.1f %%' % (mult, legal, conf))
            if bad:
                self.add('F05', message='Diferencias en la tabla del FSP: ' + '; '.join(bad),
                         suggestion='Revise las variables económicas FSOL y FSUB del año.')
        # Empleados con más de un contrato
        by_emp = {}
        for cid, c in ds['contracts'].items():
            if c.get('in_form'):
                by_emp.setdefault(c.get('employee_id'), []).append(c)
        for emp, cs in by_emp.items():
            if emp and len(cs) > 1:
                self.add('F06', cs[0]['id'],
                         message='%s tiene %d contratos en la planilla: %s.' % (
                             cs[0]['employee'], len(cs), ', '.join(c['name'] for c in cs)),
                         suggestion='Verifique que los días de ambos contratos no se crucen y que el IBC total no supere 25 SMMLV.')
        if not ds.get('has_previous_form'):
            self.add('F07', message='No se encontró planilla pagada del periodo anterior.',
                     suggestion='La validación de variaciones (I09) no se pudo ejecutar.')

    # ----------------------------------------------------------------- #
    def check_contract(self, c, lines):
        p = self.p
        cid = c['id']
        smmlv = self.smmlv
        emp = c['employee']
        tol_ibc = self.tol('I03', p.get('tolerance_ibc', 1000))
        tol_cot = self.tol('C02', p.get('tolerance_cot', 1000))
        pay = c.get('payroll', {})
        main_lines = [l for l in lines if l['main']]
        main = main_lines[0] if main_lines else None
        is_int = c.get('type_class') == 'int'
        is_apr = c.get('fiscal_type') in ('12', '19', '23') or c.get('type_class') == 'apr'
        retired = is_apr or (c.get('fiscal_subtype') not in ('00', None, False, ''))
        # Reproduce la conversión de tipo de cotizante de hr_payroll_co
        f_type = lines[0].get('fiscal_code') or c.get('fiscal_type')

        # ------------------------------ Días ------------------------------ #
        exp_days = expected_days(c, self.start, self.end)
        tot_eps_days = sum(l['eps_days'] or 0 for l in lines)
        tot_pens_days = sum(l['pens_days'] or 0 for l in lines)
        if c.get('apprentice_to_worker_date') and in_period(c['apprentice_to_worker_date'], self.start, self.end):
            pass  # dos tramos (lectivo/productivo): se valida el total igual
        if exp_days and tot_eps_days != exp_days and not (
                self.end.month == 2 and tot_eps_days in (exp_days - 2, exp_days - 1, exp_days)):
            self.add('D01', cid, main, field_name='eps_days',
                     message='%s: suma de días salud = %d; días esperados del periodo = %d (inicio %s, retiro %s).'
                     % (emp, tot_eps_days, exp_days, c.get('date_start') or '-', c.get('settlement_date') or '-'),
                     current=tot_eps_days, expected=exp_days,
                     suggestion='Revise ausencias superpuestas, el día 31, fechas de ingreso/retiro o líneas duplicadas.')
        for fld, label in (('eps_days', 'salud'), ('pens_days', 'pensión'), ('arl_days', 'riesgos'), ('ccf_days', 'CCF')):
            tot = sum(l[fld] or 0 for l in lines)
            if tot > 30:
                self.add('D02', cid, main, field_name=fld, current=tot, expected=30,
                         message='%s: %d días de %s en el periodo.' % (emp, tot, label),
                         suggestion='Elimine líneas duplicadas o ajuste los días de la novedad.')
        if not retired and not is_apr and tot_pens_days != tot_eps_days:
            self.add('D03', cid, main, field_name='pens_days', current=tot_pens_days, expected=tot_eps_days,
                     message='%s: días pensión %d vs días salud %d sin ser pensionado ni aprendiz.'
                     % (emp, tot_pens_days, tot_eps_days),
                     suggestion='Iguale los días de pensión a los de salud o revise el subtipo de cotizante.')
        hours_day = (p.get('hours_month') or 220.0) / 30.0
        for l in lines:
            exp_h = int(round((l['eps_days'] or 0) * hours_day))
            if l.get('w_hours') is not None and abs((l['w_hours'] or 0) - exp_h) > 1:
                self._d04.append((cid, l, exp_h))

        # ------------------------------ IBC ------------------------------- #
        global_ibc_sum = 0.0
        for l in lines:
            days = l['eps_days'] or 0
            min_ibc = smmlv / 30.0 * days
            if f_type != '51' and days and l['eps_ibc'] and l['eps_ibc'] + 1 < min_ibc:
                self.add('I01', cid, l, field_name='eps_ibc', current=l['eps_ibc'], expected=ceil_peso(min_ibc),
                         message='%s: IBC salud %s para %d días; mínimo %s.' % (emp, money(l['eps_ibc']), days, money(min_ibc)),
                         suggestion='Ajuste el IBC al SMMLV proporcional; si es tiempo parcial use tipo de cotizante 51.',
                         apply_field='eps_ibc', apply_value=ceil_peso(min_ibc))
            if l['pens_days'] and l['pens_ibc'] and l['pens_ibc'] + 1 < smmlv / 30.0 * l['pens_days'] and f_type != '51':
                self.add('I01', cid, l, field_name='pens_ibc', current=l['pens_ibc'],
                         expected=ceil_peso(smmlv / 30.0 * l['pens_days']),
                         message='%s: IBC pensión %s por debajo del mínimo.' % (emp, money(l['pens_ibc'])),
                         suggestion='Ajuste el IBC de pensión al SMMLV proporcional.',
                         apply_field='pens_ibc', apply_value=ceil_peso(smmlv / 30.0 * l['pens_days']))
            global_ibc_sum += l['eps_ibc'] or 0
            if l['eps_ibc'] and abs(l['eps_ibc'] - round(l['eps_ibc'])) > 0.001:
                self.add('I07', cid, l, field_name='eps_ibc', current=l['eps_ibc'], expected=ceil_peso(l['eps_ibc']),
                         message='%s: IBC %s con decimales.' % (emp, l['eps_ibc']),
                         suggestion='Aproxime el IBC al peso superior.', apply_field='eps_ibc',
                         apply_value=ceil_peso(l['eps_ibc']))
            # IBC iguales entre subsistemas en líneas normales
            if not retired and not is_apr and f_type != '23':
                vals = {'pensión': l['pens_ibc'], 'salud': l['eps_ibc']}
                if l['main'] and f_type != '12':
                    vals['riesgos'] = l['arl_ibc']
                nz = [v for v in vals.values() if v]
                if len(nz) > 1 and max(nz) - min(nz) > 1:
                    self.add('I04', cid, l, field_name='pens_ibc', current=l['pens_ibc'], expected=l['eps_ibc'],
                             message='%s: IBC diferentes en la misma línea: %s.' % (
                                 emp, ', '.join('%s %s' % (k, money(v)) for k, v in vals.items())),
                             suggestion='Para un dependiente el IBC de pensión, salud y ARL debe ser el mismo.')
        if global_ibc_sum > self.k_max * smmlv + 1:
            self.add('I02', cid, main, field_name='eps_ibc', current=global_ibc_sum, expected=self.k_max * smmlv,
                     message='%s: IBC total %s supera %s SMMLV (%s).' % (emp, money(global_ibc_sum), self.k_max, money(self.k_max * smmlv)),
                     suggestion='Limite el IBC a 25 SMMLV; distribuya el tope entre las líneas.')

        # Recalculo del IBC principal desde la nómina (Ley 1393/2010, art. 30)
        salarial = pay.get('salarial', 0.0)
        non_sal = pay.get('non_salarial', 0.0)
        leave_amt = pay.get('leave_amount', 0.0)
        total_rem = salarial + non_sal
        top40 = total_rem * self.k_nonsal
        excess = max(0.0, non_sal - top40)
        factor = self.k_int_factor if is_int else 1.0
        amount = (salarial + leave_amt + excess) * factor
        amount = min(amount, self.k_max * smmlv)
        amount -= leave_amt * factor
        main_days = main['eps_days'] if main else 0
        exp_main_ibc = None
        if main and main_days and not is_apr:
            prorated = smmlv / 30.0 * main_days
            exp_main_ibc = ceil_peso(min(max(amount, prorated), self.k_max * prorated))
            if pay.get('has_payslip') and abs((main['eps_ibc'] or 0) - exp_main_ibc) > tol_ibc:
                detail = ('salarial %s, no salarial %s, 40%% de la remuneración %s, exceso %s%s'
                          % (money(salarial), money(non_sal), money(top40), money(excess),
                             ', factor integral 70 %' if is_int else ''))
                cause = ''
                if excess > 0 and (main['eps_ibc'] or 0) < exp_main_ibc:
                    cause = ' Los pagos no salariales superan el 40 % y el exceso no quedó en el IBC.'
                elif (main['eps_ibc'] or 0) > exp_main_ibc:
                    cause = ' El IBC reportado es mayor: revise conceptos no salariales incluidos como salariales o nómina en borrador.'
                self.add('I03', cid, main, field_name='eps_ibc', current=main['eps_ibc'], expected=exp_main_ibc,
                         message='%s: IBC línea principal %s vs recalculado %s (%s).%s'
                         % (emp, money(main['eps_ibc']), money(exp_main_ibc), detail, cause),
                         suggestion='Revise la categoría de los conceptos de nómina (salarial / no salarial) y recalcule la planilla.')
        # Base CCF / parafiscales (Ley 21/1982)
        if main and not is_apr:
            # Solo las líneas que cotizan a la caja: incapacidades y SLN reportan base sin tarifa
            ccf_sum = sum(l['ccf_ibc'] or 0 for l in lines if l.get('ccf_rate'))
            exp_ccf = (salarial + pay.get('vac_paid', 0.0) + pay.get('vac_money', 0.0)) * factor
            if pay.get('has_payslip') and exp_ccf and abs(ccf_sum - exp_ccf) > max(tol_ibc, exp_ccf * 0.02):
                self.add('I08', cid, main, field_name='ccf_ibc', current=ccf_sum, expected=round(exp_ccf),
                         message='%s: IBC CCF total %s vs pagos salariales del mes %s (salarial %s + vacaciones %s + vacaciones en dinero %s%s).'
                         % (emp, money(ccf_sum), money(exp_ccf), money(salarial), money(pay.get('vac_paid', 0)),
                            money(pay.get('vac_money', 0)), ', × 70 %' if is_int else ''),
                         suggestion='Valide que la CCF se liquide sobre todo pago salarial (incluidas vacaciones) y no sobre pagos no salariales ni incapacidades.')

        # Variación frente al mes anterior
        prev = c.get('previous') or {}
        if prev.get('days') and main and not any([
                main.get('vsp'), main.get('vst'), main.get('ing') == 'X', main.get('ret') == 'X']):
            prev30 = prev['ibc'] / prev['days'] * 30.0
            cur_days = sum(l['eps_days'] or 0 for l in lines)
            cur30 = (global_ibc_sum / cur_days * 30.0) if cur_days else 0
            has_novelty = any(not l['main'] for l in lines)
            if prev30 and not has_novelty:
                var = (cur30 - prev30) / prev30
                if abs(var) > (p.get('variation_threshold', 0.10)):
                    self.add('I09', cid, main, field_name='eps_ibc', current=round(cur30), expected=round(prev30),
                             message='%s: IBC (base 30 días) pasó de %s a %s (%+.1f %%) sin VSP, VST ni novedades.'
                             % (emp, money(prev30), money(cur30), var * 100),
                             suggestion='Sustente la variación: marque VSP si cambió el salario o VST si hubo devengos variables; '
                                        'si no hay causa, revise los conceptos de nómina.')

        # Ausencias: IBC esperado
        for l in lines:
            cat = l.get('leave_category')
            if not cat or l['main']:
                continue
            lv = c.get('leaves_by_id', {}).get(l.get('leave_id'))
            days = l['eps_days'] or 0
            if cat in ('SICKNESS', 'MAT_LIC', 'PAT_LIC', 'AT_EP') and lv and days:
                exp = max(lv.get('amount_in_period', 0.0) * factor, smmlv / 30.0 * days)
                if abs((l['eps_ibc'] or 0) - exp) > max(tol_ibc, 1000):
                    self.add('I05', cid, l, field_name='eps_ibc', current=l['eps_ibc'], expected=ceil_peso(exp),
                             message='%s: línea %s (%d días) con IBC %s; valor reconocido de la ausencia en el periodo %s.'
                             % (emp, LEAVE_INDICATOR.get(cat), days, money(l['eps_ibc']),
                                money(lv.get('amount_in_period', 0.0))),
                             suggestion='El IBC de la novedad es el valor de la incapacidad/licencia (o el SMMLV proporcional si es menor). '
                                        'Si la empresa paga complemento salarial, valide la política "complemento EG".')
            prev_ibc = (lv or {}).get('ibc_previous') or c.get('ibc_previous_month')
            if cat in ('VAC', 'PAY') and prev_ibc and days:
                exp = prev_ibc / 30.0 * days
                if abs((l['eps_ibc'] or 0) - exp) > max(tol_ibc, 1000) and not is_int:
                    self.add('I06', cid, l, field_name='eps_ibc', current=l['eps_ibc'], expected=ceil_peso(exp),
                             message='%s: %s %d días con IBC %s; IBC del mes anterior proporcional %s.'
                             % (emp, LEAVE_INDICATOR.get(cat), days, money(l['eps_ibc']), money(exp)),
                             suggestion='Para vacaciones y licencias remuneradas use el IBC del mes anterior al inicio del disfrute.')

        # ------------------------------ Tarifas --------------------------- #
        pen_ee = p['pen_rate_employee'] / 100.0
        pen_er = p['pen_rate_employer'] / 100.0
        eps_ee = p['eps_rate_employee'] / 100.0
        eps_er = p['eps_rate_employer'] / 100.0
        total_dev = salarial + leave_amt + non_sal + pay.get('vac_money', 0.0)
        g_ibc = main['global_ibc'] if main else global_ibc_sum
        lim = self.k_exo * smmlv
        if p.get('apply_parafiscal_pila'):
            exp_exo = (g_ibc or 0) < lim
            criterion = 'IBC global %s' % money(g_ibc)
        else:
            exp_exo = total_dev < lim
            criterion = 'total devengado %s' % money(total_dev)
        alt = ((g_ibc or 0) < lim) != (total_dev < lim)
        exp_exo = exp_exo and not is_int and not is_apr
        if f_type == '23':
            exp_exo = True
        if c.get('company_exoneration') is False:
            exp_exo = False
        for l in lines:
            if bool(l['exonerated']) != bool(exp_exo):
                self.add('T06', cid, l, field_name='exonerated', current=bool(l['exonerated']), expected=bool(exp_exo),
                         message='%s: exonerado = %s; según %s frente a 10 SMMLV (%s) debería ser %s.'
                         % (emp, 'Sí' if l['exonerated'] else 'No', criterion, money(lim),
                            'Sí' if exp_exo else 'No'),
                         suggestion='Corrija el indicador de exoneración y las tarifas de salud empleador, SENA e ICBF.',
                         apply_field='exonerated', apply_value=bool(exp_exo))
                break
        if alt and not is_int and not is_apr:
            self.add('T09', cid, main,
                     message='%s: con IBC global %s queda %s 10 SMMLV, pero con total devengado %s queda %s.'
                     % (emp, money(g_ibc), 'bajo' if (g_ibc or 0) < lim else 'sobre', money(total_dev),
                        'bajo' if total_dev < lim else 'sobre'),
                     suggestion='Defina con el revisor fiscal el criterio de medición (la política "Aplicar parafiscales PILA" usa el IBC).')

        for l in lines:
            sln = bool(l['sln'])
            # Pensión
            if retired and not (p.get('labor_reform') and is_apr and f_type not in ('12', '19')):
                exp_pen = 0.0
            elif sln:
                exp_pen = pen_er
            else:
                exp_pen = pen_ee + pen_er
            if c.get('high_risk') and exp_pen and not sln:
                exp_pen += self.k_high_risk
            if l['pens_days'] and abs((l['pens_rate'] or 0) - exp_pen) > 0.0001:
                self.add('T01', cid, l, field_name='pens_rate', current=l['pens_rate'], expected=round(exp_pen, 4),
                         message='%s: tarifa pensión %s; esperada %s%s%s.' % (
                             emp, pct(l['pens_rate']), pct(exp_pen), ' (alto riesgo)' if c.get('high_risk') else '',
                             ' (licencia no remunerada: solo empleador)' if sln else ''),
                         suggestion='Ajuste la tarifa de pensión.' + (
                             ' Actividad de alto riesgo: 26 % (Decreto 2090/2003).' if c.get('high_risk') else ''),
                         apply_field='pens_rate', apply_value=round(exp_pen, 4))
            if retired and (l['pens_rate'] or l['pens_cot']) and not (p.get('labor_reform') and is_apr):
                self.add('A03', cid, l, field_name='pens_cot', current=l['pens_cot'], expected=0.0,
                         message='%s: subtipo %s / tipo %s con aporte a pensión %s.' % (
                             emp, c.get('fiscal_subtype') or '00', f_type, money(l['pens_cot'])),
                         suggestion='Ponga la tarifa y días de pensión en cero o corrija el subtipo de cotizante.')
            # Salud
            if sln:
                exp_eps = 0.0
            elif is_apr or is_int or not exp_exo:
                exp_eps = eps_ee + eps_er
            else:
                exp_eps = eps_ee
            if f_type == '23':
                exp_eps = l['eps_rate'] or 0
            if l['eps_days'] and abs((l['eps_rate'] or 0) - exp_eps) > 0.0001:
                self.add('T02', cid, l, field_name='eps_rate', current=l['eps_rate'], expected=round(exp_eps, 4),
                         message='%s: tarifa salud %s; esperada %s (%s).' % (
                             emp, pct(l['eps_rate']), pct(exp_eps),
                             'SLN' if sln else ('exonerado' if exp_exo else 'no exonerado')),
                         suggestion='Ajuste la tarifa de salud de acuerdo con la exoneración del art. 114-1 ET.',
                         apply_field='eps_rate', apply_value=round(exp_eps, 4))
            # ARL
            if l['main'] and f_type != '12':
                risk = str(c.get('risk_name') or l.get('arl_risk') or '').strip()[:1]
                rng = self.arl_table.get(risk)
                rate_pct = (l['arl_rate'] or 0) * 100
                if rng and l['arl_days'] and not (rng[0] - 0.0005 <= rate_pct <= rng[2] + 0.0005):
                    self.add('T03', cid, l, field_name='arl_rate', current=l['arl_rate'], expected=rng[1] / 100,
                             message='%s: clase de riesgo %s con tarifa %.3f %%; rango legal %.3f %% – %.3f %% (inicial %.3f %%).'
                             % (emp, risk, rate_pct, rng[0], rng[2], rng[1]),
                             suggestion='Corrija el porcentaje en la clase de riesgo del contrato.',
                             apply_field='arl_rate', apply_value=rng[1] / 100)
                elif not rng and l['arl_days']:
                    self.add('T03', cid, l, field_name='arl_risk', current=l.get('arl_risk'), expected='1-5',
                             message='%s: la clase de riesgo "%s" no es reconocible (1 a 5).' % (emp, l.get('arl_risk')),
                             suggestion='Use como nombre de la clase de riesgo el número 1 a 5.')
            elif not l['main'] and (l['arl_rate'] or l['arl_cot']):
                self.add('T04', cid, l, field_name='arl_rate', current=l['arl_rate'], expected=0.0,
                         message='%s: línea de %s con ARL %s.' % (emp, LEAVE_INDICATOR.get(l.get('leave_category'), 'novedad'),
                                                               money(l['arl_cot'])),
                         suggestion='En incapacidades, licencias y vacaciones no se cotiza ARL.',
                         apply_field='arl_rate', apply_value=0.0)
            # CCF
            if l['main'] and l['ccf_days'] and not is_apr and abs((l['ccf_rate'] or 0) - self.k_ccf) > 0.0001:
                self.add('T05', cid, l, field_name='ccf_rate', current=l['ccf_rate'], expected=self.k_ccf,
                         message='%s: tarifa CCF %s en la línea principal.' % (emp, pct(l['ccf_rate'])),
                         suggestion='La CCF es %s sobre la nómina salarial.' % pct(self.k_ccf, 1), apply_field='ccf_rate', apply_value=self.k_ccf)
            if is_apr and (l['ccf_cot'] or l['sena_cot'] or l['icbf_cot']):
                self.add('A05', cid, l, field_name='ccf_cot', current=(l['ccf_cot'] or 0) + (l['sena_cot'] or 0) + (l['icbf_cot'] or 0),
                         expected=0.0, message='%s: aprendiz con CCF/SENA/ICBF.' % emp,
                         suggestion='Los aprendices no cotizan a CCF, SENA ni ICBF.')
            # SENA / ICBF
            exp_sena, exp_icbf = (self.k_sena, self.k_icbf) if (not exp_exo and not sln and not is_apr) else (0.0, 0.0)
            if is_int and not sln:
                exp_sena, exp_icbf = self.k_sena, self.k_icbf
            if (abs((l['sena_rate'] or 0) - exp_sena) > 0.0001 or abs((l['icbf_rate'] or 0) - exp_icbf) > 0.0001):
                self.add('T07', cid, l, field_name='sena_rate', current=l['sena_rate'], expected=exp_sena,
                         message='%s: SENA %s / ICBF %s; esperado %s / %s.' % (
                             emp, pct(l['sena_rate']), pct(l['icbf_rate']), pct(exp_sena), pct(exp_icbf)),
                         suggestion='Ajuste las tarifas de SENA e ICBF según la exoneración.',
                         apply_field='sena_rate', apply_value=exp_sena)
            # FSP
            if not retired and not sln and l['pens_ibc']:
                legal = fsp_legal_rate(g_ibc, smmlv, self.fsp_table) / 100.0
                exp_fsp = ceil100(l['pens_ibc'] * min(legal, 0.005)) + ceil100(l['pens_ibc'] * max(legal - 0.005, 0)) \
                    if legal else 0.0
                cur_fsp = (l['fsol'] or 0) + (l['fsub'] or 0)
                if abs(cur_fsp - exp_fsp) > 200:
                    self.add('T08', cid, l, field_name='fsol', current=cur_fsp, expected=exp_fsp,
                             message='%s: FSP reportado %s; esperado %s (IBC global %s = %.2f SMMLV → %.1f %%).'
                             % (emp, money(cur_fsp), money(exp_fsp), money(g_ibc), (g_ibc or 0) / smmlv, legal * 100),
                             suggestion='Revise la tabla FSOL/FSUB y la base usada (IBC global de todas las líneas).')
            # Total pensión
            exp_total = (l['pens_cot'] or 0) + (l['ap_vol_contributor'] or 0)
            if abs((l['pens_total'] or 0) - exp_total) > 1:
                self.add('C05', cid, l, field_name='pens_total', current=l['pens_total'], expected=exp_total,
                         message='%s: aportes totales de pensión %s ≠ cotización %s + voluntarios %s.' % (
                             emp, money(l['pens_total']), money(l['pens_cot']), money(l['ap_vol_contributor'])),
                         suggestion='Recalcule la planilla.', apply_field='pens_total', apply_value=exp_total)
            # Redondeo / cálculo de cada cotización
            for cot_f, ibc_f, rate_f, label in COT_MAP:
                exp_c = ceil100((l[ibc_f] or 0) * (l[rate_f] or 0))
                if abs((l[cot_f] or 0) - exp_c) > 0.5:
                    self.add('C01', cid, l, field_name=cot_f, current=l[cot_f], expected=exp_c,
                             message='%s: %s = %s; IBC %s × %s = %s (múltiplo de 100 superior).'
                             % (emp, label, money(l[cot_f]), money(l[ibc_f]), pct(l[rate_f]), money(exp_c)),
                             suggestion='Corrija la cotización de %s.' % label, apply_field=cot_f, apply_value=exp_c)

        # Cruce con deducciones de nómina
        ded = pay.get('deductions', {})
        # Sin el cruce si hay nóminas del periodo sin pagar (F03 ya lo advierte: los descuentos aún no son finales)
        # ni para aprendices, cuyo aporte a salud lo paga en su totalidad el empleador.
        if pay.get('has_payslip') and not pay.get('has_unpaid') and not is_apr:
            exp_ded_pens = sum((l['pens_ibc'] or 0) * pen_ee for l in lines if l['pens_days'] and not l['sln'] and not retired)
            exp_ded_eps = sum((l['eps_ibc'] or 0) * eps_ee for l in lines if l['eps_days'] and not l['sln'])
            n = len(lines)
            for code, exp, rule, label in (('DED_PENS', exp_ded_pens, 'C02', 'pensión'),
                                          ('DED_EPS', exp_ded_eps, 'C03', 'salud')):
                got = abs(ded.get(code, 0.0))
                if code == 'DED_PENS':
                    got += abs(ded.get('DED_PENS_PUBLIC', 0.0)) + abs(ded.get('DED_PENS_ACCAI', 0.0))
                if abs(got - exp) > tol_cot + 100 * n:
                    self.add(rule, cid, main, field_name='pens_ibc' if rule == 'C02' else 'eps_ibc',
                             current=round(got), expected=round(exp),
                             message='%s: descontado en nómina por %s %s; 4 %% del IBC reportado %s (dif. %s).'
                             % (emp, label, money(got), money(exp), money(got - exp)),
                             suggestion='Si la nómina descontó de más o de menos, ajuste con novedad en la próxima nómina; '
                                        'si el error es de la PILA, corrija el IBC. Revise vacaciones pagadas por anticipado.')
            fsp_ded = abs(ded.get('FOND_SOL', 0.0)) + abs(ded.get('FOND_SUB', 0.0))
            fsp_pila = sum((l['fsol'] or 0) + (l['fsub'] or 0) for l in lines)
            if abs(fsp_ded - fsp_pila) > tol_cot:
                self.add('C04', cid, main, field_name='fsol', current=round(fsp_ded), expected=round(fsp_pila),
                         message='%s: FSP descontado en nómina %s vs reportado en planilla %s.' % (
                             emp, money(fsp_ded), money(fsp_pila)),
                         suggestion='La nómina calcula el FSP sobre el IBD y la planilla sobre el IBC global: valide ambas bases.')

        # ------------------------------ Novedades ------------------------- #
        start_in = in_period(c.get('date_start'), self.start, self.end)
        ing_lines = [l for l in lines if l.get('ing') == 'X']
        if start_in and not ing_lines:
            self.add('N01', cid, main, field_name='ing', current=' ', expected='X',
                     message='%s ingresó el %s y no tiene ING = X.' % (emp, c['date_start']),
                     suggestion='Marque ING = X en la línea principal con la fecha de ingreso.',
                     apply_field='ing', apply_value='X')
        if ing_lines and not start_in and not in_period(c.get('apprentice_to_worker_date'), self.start, self.end):
            self.add('N01', cid, ing_lines[0], field_name='ing', current='X', expected=' ',
                     message='%s tiene ING = X pero su contrato inició el %s.' % (emp, c.get('date_start')),
                     suggestion='Quite el indicador de ingreso.', apply_field='ing', apply_value=' ')
        settle_in = in_period(c.get('settlement_date'), self.start, self.end)
        ret_lines = [l for l in lines if l.get('ret') == 'X']
        if settle_in and not ret_lines:
            self.add('N02', cid, main, field_name='ret', current=' ', expected='X',
                     message='%s se liquidó el %s y no tiene RET = X.' % (emp, c['settlement_date']),
                     suggestion='Marque RET = X con la fecha de retiro; sin el retiro la EPS/AFP seguirá esperando aportes.',
                     apply_field='ret', apply_value='X')
        if ret_lines and not settle_in and not in_period(c.get('apprentice_to_worker_date'), self.start, self.end):
            self.add('N02', cid, ret_lines[0], field_name='ret', current='X', expected=' ',
                     message='%s tiene RET = X sin fecha de liquidación en el periodo.' % emp,
                     suggestion='Quite el indicador de retiro o registre la liquidación.', apply_field='ret', apply_value=' ')
        wage_changes = [w for w in c.get('wage_changes', []) if in_period(w[0], self.start, self.end)]
        if main:
            if wage_changes and not main.get('vsp') and not start_in:
                self.add('N03', cid, main, field_name='vsp', current=False, expected=True,
                         message='%s: cambio de salario el %s a %s y no se marcó VSP.' % (
                             emp, wage_changes[0][0], money(wage_changes[0][1])),
                         suggestion='Marque VSP con la fecha de inicio de la variación.',
                         apply_field='vsp', apply_value=True)
            if main.get('vsp') and not wage_changes:
                self.add('N04', cid, main, field_name='vsp', current=True, expected=False,
                         message='%s: VSP marcada sin historial de cambio salarial en el periodo.' % emp,
                         suggestion='Quite VSP o registre el cambio en el historial salarial del contrato.',
                         apply_field='vsp', apply_value=False)
            variable = pay.get('variable', 0.0)
            if not is_apr:
                if (variable > 0 or excess > 0) and not main.get('vst'):
                    self.add('N05', cid, main, field_name='vst', current=False, expected=True,
                             message='%s: %s sin VST.' % (emp, ' y '.join(x for x in (
                                 'devengos variables %s' % money(variable) if variable > 0 else '',
                                 'exceso no salarial sobre el 40 %% de %s' % money(excess) if excess > 0 else '') if x)),
                             suggestion='Marque VST y tipo de salario V.', apply_field='vst', apply_value=True)
                if main.get('vst') and variable <= 0 and excess <= 0 and not pay.get('vst_novelty'):
                    self.add('N06', cid, main, field_name='vst', current=True, expected=False,
                             message='%s: VST marcada y no hay devengos variables en la nómina.' % emp,
                             suggestion='Quite VST salvo que exista una novedad que la sustente.',
                             apply_field='vst', apply_value=False)
            exp_wt = 'X' if is_int else (' ' if is_apr else ('V' if main.get('vst') else 'F'))
            if (main.get('wage_type') or ' ') != exp_wt:
                self.add('N10', cid, main, field_name='wage_type', current=main.get('wage_type'), expected=exp_wt,
                         message='%s: tipo de salario "%s"; esperado "%s".' % (emp, main.get('wage_type'), exp_wt),
                         suggestion='Ajuste el tipo de salario.', apply_field='wage_type', apply_value=exp_wt)
            exp_wage = c.get('wage_period_end') or 0
            if not p.get('take_net_salary_in_pila'):
                exp_wage = max(exp_wage, smmlv)
            if exp_wage and abs((main.get('wage') or 0) - exp_wage) > 1:
                self.add('N11', cid, main, field_name='wage', current=main.get('wage'), expected=exp_wage,
                         message='%s: salario en planilla %s vs contrato %s.' % (emp, money(main.get('wage')), money(exp_wage)),
                         suggestion='Actualice el salario básico.', apply_field='wage', apply_value=exp_wage)
        # Ausencias vs líneas
        line_by_leave = {}
        for l in lines:
            if l.get('leave_id'):
                line_by_leave.setdefault(l['leave_id'], []).append(l)
        for lv in c.get('leaves', []):
            if lv['category'] not in LEAVE_INDICATOR:
                continue
            ls = line_by_leave.get(lv['id'])
            if not ls:
                if settle_in and not main:
                    continue
                self.add('N07', cid, main, field_name='leave_id', current=None, expected=lv['name'],
                         message='%s: ausencia %s (%s) del %s al %s, %d días en el periodo, sin línea de novedad.'
                         % (emp, lv['name'], LEAVE_INDICATOR[lv['category']], lv['start_in_period'], lv['end_in_period'],
                            lv['days_in_period']),
                         suggestion='Recalcule la planilla; si persiste, revise que la ausencia esté validada y asociada al contrato.')
                continue
            d = sum(x['eps_days'] or 0 for x in ls)
            if d != lv['days_in_period'] and abs(d - lv['days_in_period']) > (2 if self.end.month == 2 else 0):
                self.add('N08', cid, ls[0], field_name='eps_days', current=d, expected=lv['days_in_period'],
                         message='%s: %s reporta %d días; la ausencia %s tiene %d días en el periodo.' % (
                             emp, LEAVE_INDICATOR[lv['category']], d, lv['name'], lv['days_in_period']),
                         suggestion='Revise el día 31, la prórroga o la segmentación de la ausencia.')
        for l in lines:
            cat = l.get('leave_category')
            pairs = {'NO_PAY': ('sln_start', 'sln_end'), 'SICKNESS': ('ige_start', 'ige_end'),
                     'MAT_LIC': ('lma_start', 'lma_end'), 'PAT_LIC': ('lma_start', 'lma_end'),
                     'VAC': ('vac_start', 'vac_end'), 'PAY': ('vac_start', 'vac_end'), 'AT_EP': ('atep_start', 'atep_end')}
            if cat in pairs and not l['main']:
                s, e = l.get(pairs[cat][0]), l.get(pairs[cat][1])
                if not s or not e or not in_period(s, self.start, self.end) or not in_period(e, self.start, self.end) or s > e:
                    self.add('N09', cid, l, field_name=pairs[cat][0], current='%s – %s' % (s, e),
                             expected='dentro de %s – %s' % (self.start, self.end),
                             message='%s: fechas de la novedad %s inválidas (%s – %s).' % (emp, LEAVE_INDICATOR[cat], s, e),
                             suggestion='Corrija las fechas de inicio y fin de la novedad.')

        # ------------------------------ Afiliación ------------------------ #
        for l in lines:
            missing = []
            if l['pens_days'] and not l.get('afp_code'):
                missing.append('AFP')
            if l['eps_days'] and not l.get('eps_code'):
                missing.append('EPS')
            if l['ccf_days'] and not l.get('ccf_code'):
                missing.append('CCF')
            if l['arl_days'] and l['main'] and not l.get('arl_code'):
                missing.append('ARL')
            if missing:
                self.add('A01', cid, l, field_name='afp_code', current=None, expected=', '.join(missing),
                         message='%s: falta código de %s.' % (emp, ', '.join(missing)),
                         suggestion='Complete la administradora en el contrato y el código en el tercero.')
                break
        if is_int and c.get('wage_period_end') and c['wage_period_end'] < self.k_int_min * smmlv:
            self.add('A02', cid, main, field_name='wage', current=c['wage_period_end'], expected=self.k_int_min * smmlv,
                     message='%s: salario integral %s inferior a %s SMMLV (%s).' % (
                         emp, money(c['wage_period_end']), self.k_int_min, money(self.k_int_min * smmlv)),
                     suggestion='Ajuste el salario o cambie la clase de contrato a regular.')
        if is_int and any(l['exonerated'] for l in lines):
            self.add('A04', cid, main, field_name='exonerated', current=True, expected=False,
                     message='%s: salario integral marcado como exonerado.' % emp,
                     suggestion='Quite la exoneración; el integral paga salud empleador, SENA e ICBF.',
                     apply_field='exonerated', apply_value=False)

        # Resultados intermedios (hoja "Base IBC")
        self.contract_calc[cid] = {
            'expected_days': exp_days, 'eps_days': tot_eps_days, 'pens_days': tot_pens_days,
            'salarial': salarial, 'non_salarial': non_sal, 'leave_amount': leave_amt,
            'total_rem': total_rem, 'top40': top40, 'excess': excess, 'factor': factor,
            'exp_main_ibc': exp_main_ibc, 'main_ibc': main['eps_ibc'] if main else 0,
            'global_ibc': g_ibc, 'ibc_sum': global_ibc_sum, 'total_dev': total_dev,
            'exp_exonerated': exp_exo, 'exonerated': bool(main and main['exonerated']),
            'fsp_rate': fsp_legal_rate(g_ibc, smmlv, self.fsp_table),
            'variable': pay.get('variable', 0.0),
        }


def run_review(dataset, rules_config=None):
    reviewer = PilaReviewer(dataset, rules_config)
    findings = reviewer.run()
    return findings, reviewer.contract_calc
