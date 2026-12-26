"""Generates data/gf_report_*.xml from a compact definition: python3 tools/gen_reports.py"""
import re
import sys
from pathlib import Path
from xml.dom import minidom
from xml.sax.saxutils import escape

OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "data"
ENGINE = '_report_custom_engine_gf_rubro'
CODE_RE = re.compile(r'\b([A-Z][A-Z0-9]*)\b')

STRICT, BEGIN, FY, BEFORE_FY, BEFORE_PERIOD = 'strict_range', 'from_beginning', 'from_fiscalyear', 'to_beginning_of_fiscalyear', 'to_beginning_of_period'


def L(code, name, sub=None, scope=STRICT, gb=True, agg=None, fig=None, hide0=False, cost=False, level=None,
      children=(), pct=True, help=None):
    return dict(code=code, name=name, sub=sub, scope=scope, gb=gb and sub is not None, agg=agg, fig=fig, hide0=hide0,
                cost=cost, level=level, children=list(children), pct=pct, help=help)


def T(code, name, children, level=0, hide0=False):
    """Title line: sum of its children."""
    agg = ' + '.join(c['code'] for c in children)
    return L(code, name, agg=agg, level=level, children=children, hide0=hide0)


def agg_formula(formula):
    return CODE_RE.sub(lambda m: f'{m.group(1)}.balance', formula)


# ── Estado de resultados de gestión ──────────────────────────────────────────
PL = [
    L('ING', 'Ingresos operacionales netos', '-ingreso_operacional', level=0),
    L('COS', 'Costo de ventas', 'costo', cost=True),
    L('UB', 'UTILIDAD BRUTA', agg='ING - COS', level=0),
    T('GOP', 'Gastos operacionales antes de depreciaciones', [
        L('GP', 'Gastos de personal', 'GASTO_PERSONAL', cost=True),
        L('GA', 'Gastos de administración', 'GASTO_ADMIN', cost=True),
        L('GV', 'Gastos de ventas', 'GASTO_VENTAS', cost=True),
        L('GOO', 'Otros gastos operacionales', 'gasto_operacional - GASTO_PERSONAL - GASTO_ADMIN - GASTO_VENTAS - DEPRECIACION',
          cost=True, hide0=True),
    ], level=1),
    L('EBITDA', 'EBITDA', agg='UB - GOP', level=0,
      help='Utilidad operacional antes de depreciaciones y amortizaciones: la caja que genera la operación.'),
    L('DA', 'Depreciaciones y amortizaciones', 'DEPRECIACION', cost=True),
    L('UO', 'UTILIDAD OPERACIONAL (EBIT)', agg='EBITDA - DA', level=0),
    L('NOP', 'Resultado no operacional', agg='IFI + OIN - GFI - OGN', level=1, children=[
        L('IFI', 'Ingresos financieros', '-INGRESOS_FIN'),
        L('OIN', 'Otros ingresos no operacionales', '-ingreso_no_operacional + INGRESOS_FIN', hide0=True),
        L('GFI', 'Gastos financieros', 'GASTOS_FIN', cost=True),
        L('OGN', 'Otros gastos no operacionales', 'gasto_no_operacional - GASTOS_FIN', cost=True, hide0=True),
    ]),
    L('UAI', 'UTILIDAD ANTES DE IMPUESTOS', agg='UO + NOP', level=0),
    L('IMP', 'Impuesto de renta', 'impuesto', cost=True),
    L('UN', 'UTILIDAD NETA', agg='UAI - IMP', level=0),
]

# ── Estado de situación financiera ───────────────────────────────────────────
OTHER_AC = 'activo_corriente - CAJA - INVERSIONES - CARTERA - OTRAS_CXC - INVENTARIOS'
OTHER_ANC = 'activo_no_corriente - ACTIVOS_FIJOS - INTANGIBLES - DIFERIDOS - OTROS_ACTIVOS_NC'
OTHER_PC = 'pasivo_corriente - OBLIG_FIN - PROVEEDORES - CXP - IMPUESTOS_PAGAR - OBLIG_LABORALES - PASIVOS_ESTIMADOS - OTROS_PASIVOS'
OTHER_PAT = 'patrimonio - CAPITAL - RESERVAS - PATRIMONIO_OTROS - UTILIDADES_RETENIDAS - UTILIDAD_EJERCICIO'
BS = [
    T('TA', 'ACTIVO', [
        T('AC', 'Activo corriente', [
            L('EFE', 'Efectivo y equivalentes', 'CAJA', BEGIN),
            L('INV', 'Inversiones de corto plazo', 'INVERSIONES', BEGIN, hide0=True),
            L('CLI', 'Clientes', 'CARTERA', BEGIN),
            L('OCC', 'Otras cuentas por cobrar', 'OTRAS_CXC', BEGIN, hide0=True),
            L('INVT', 'Inventarios', 'INVENTARIOS', BEGIN),
            L('OAC', 'Otros activos corrientes', OTHER_AC, BEGIN, hide0=True),
        ], level=1),
        T('ANC', 'Activo no corriente', [
            L('PPE', 'Propiedad, planta y equipo', 'ACTIVOS_FIJOS', BEGIN),
            L('INTG', 'Intangibles', 'INTANGIBLES', BEGIN, hide0=True),
            L('DIF', 'Activos diferidos', 'DIFERIDOS', BEGIN, hide0=True),
            L('OLP', 'Otros activos de largo plazo', 'OTROS_ACTIVOS_NC', BEGIN, hide0=True),
            L('OANC', 'Otros activos no corrientes', OTHER_ANC, BEGIN, hide0=True),
        ], level=1),
    ]),
    T('TP', 'PASIVO', [
        T('PC', 'Pasivo corriente', [
            L('OBF', 'Obligaciones financieras', '-OBLIG_FIN', BEGIN, hide0=True),
            L('PRV', 'Proveedores', '-PROVEEDORES', BEGIN),
            L('CXP', 'Cuentas por pagar', '-CXP', BEGIN, hide0=True),
            L('IMPP', 'Impuestos por pagar', '-IMPUESTOS_PAGAR', BEGIN, hide0=True),
            L('LAB', 'Obligaciones laborales', '-OBLIG_LABORALES', BEGIN, hide0=True),
            L('EST', 'Pasivos estimados y provisiones', '-PASIVOS_ESTIMADOS', BEGIN, hide0=True),
            L('OPA', 'Otros pasivos', '-OTROS_PASIVOS', BEGIN, hide0=True),
            L('OPC', 'Otros pasivos corrientes', f'-({OTHER_PC})', BEGIN, hide0=True),
        ], level=1),
        T('PNC', 'Pasivo no corriente', [
            L('PLP', 'Pasivos de largo plazo', '-pasivo_no_corriente', BEGIN, hide0=True),
        ], level=1, hide0=True),
    ]),
    T('PAT', 'PATRIMONIO', [
        L('CAP', 'Capital social', '-CAPITAL', BEGIN),
        L('RES', 'Reservas', '-RESERVAS', BEGIN, hide0=True),
        L('OPT', 'Otras cuentas de patrimonio', '-PATRIMONIO_OTROS', BEGIN, hide0=True),
        L('URE', 'Utilidades de ejercicios anteriores', '-UTILIDADES_RETENIDAS', BEGIN, hide0=True),
        L('UEC', 'Resultado del ejercicio trasladado', '-UTILIDAD_EJERCICIO', BEGIN, hide0=True),
        L('OPT2', 'Otros movimientos patrimoniales', f'-({OTHER_PAT})', BEGIN, hide0=True),
        L('RAN', 'Resultados de ejercicios anteriores sin cerrar', '-resultados', BEFORE_FY, gb=False, hide0=True),
        L('UEJ', 'Utilidad del ejercicio', '-resultados', FY, gb=False),
    ]),
    L('TPP', 'TOTAL PASIVO + PATRIMONIO', agg='TP + PAT', level=0),
    L('CUA', 'Diferencia (debe ser cero)', agg='TA - TPP', level=0, hide0=True, pct=False),
    L('IND', 'INDICADORES', level=0, pct=False, children=[
        L('KT', 'Capital de trabajo', agg='AC - PC', pct=False),
        L('RC', 'Razón corriente (veces)', agg='AC / PC', fig='float', pct=False),
        L('PAC', 'Prueba ácida (veces)', agg='(AC - INVT) / PC', fig='float', pct=False),
        L('END', 'Endeudamiento total (%)', agg='TP / TA * 100', fig='percentage', pct=False),
        L('APA', 'Apalancamiento: pasivo / patrimonio (veces)', agg='TP / PAT', fig='float', pct=False),
        L('DFN', 'Deuda financiera neta de caja', agg='OBF + PLP - EFE - INV', pct=False),
    ]),
]

# ── Flujo de efectivo, método indirecto ──────────────────────────────────────
CF = [
    T('FO', 'FLUJO DE EFECTIVO DE LA OPERACIÓN', [
        L('UNC', 'Utilidad neta del período', '-resultados', gb=False),
        L('DAC', 'Más: depreciaciones y amortizaciones', 'DEPRECIACION'),
        T('VKT', 'Cambios en el capital de trabajo', [
            L('VCL', '(Aumento) disminución de clientes', '-CARTERA'),
            L('VOC', '(Aumento) disminución de otras cuentas por cobrar', '-OTRAS_CXC', hide0=True),
            L('VIN', '(Aumento) disminución de inventarios', '-INVENTARIOS'),
            L('VOA', '(Aumento) disminución de otros activos corrientes', f'-({OTHER_AC})', hide0=True),
            L('VPR', 'Aumento (disminución) de proveedores', '-PROVEEDORES'),
            L('VCP', 'Aumento (disminución) de cuentas por pagar', '-CXP', hide0=True),
            L('VIM', 'Aumento (disminución) de impuestos por pagar', '-IMPUESTOS_PAGAR', hide0=True),
            L('VLA', 'Aumento (disminución) de obligaciones laborales', '-OBLIG_LABORALES', hide0=True),
            L('VES', 'Aumento (disminución) de pasivos estimados', '-PASIVOS_ESTIMADOS', hide0=True),
            L('VOP', 'Aumento (disminución) de otros pasivos', '-OTROS_PASIVOS', hide0=True),
            L('VOPC', 'Aumento (disminución) de otros pasivos corrientes', f'-({OTHER_PC})', hide0=True),
        ], level=1),
    ]),
    T('FI', 'FLUJO DE EFECTIVO DE INVERSIÓN', [
        T('CPX', 'Compra neta de activos fijos, intangibles y diferidos', [
            L('VANC', 'Variación de activos no corrientes', '-activo_no_corriente'),
            L('DACX', 'Menos: depreciaciones y amortizaciones del período', '-DEPRECIACION', gb=False),
        ], level=1),
        L('VINV', '(Aumento) disminución de inversiones de corto plazo', '-INVERSIONES', hide0=True),
    ]),
    T('FF', 'FLUJO DE EFECTIVO DE FINANCIACIÓN', [
        L('VOF', 'Aumento (disminución) de obligaciones financieras', '-OBLIG_FIN', hide0=True),
        L('VPL', 'Aumento (disminución) de pasivos de largo plazo', '-pasivo_no_corriente', hide0=True),
        L('VPA', 'Aportes, dividendos y otros movimientos del patrimonio', '-patrimonio', hide0=True),
    ]),
    L('VAR', 'AUMENTO (DISMINUCIÓN) NETO DEL EFECTIVO', agg='FO + FI + FF', level=0),
    L('EIN', 'Efectivo al inicio del período', 'CAJA', BEFORE_PERIOD, gb=False, level=0),
    L('EFI', 'EFECTIVO AL FINAL DEL PERÍODO', agg='EIN + VAR', level=0),
    L('EBA', 'Efectivo según el estado de situación financiera', 'CAJA', BEGIN, level=1),
    L('DCF', 'Diferencia (debe ser cero)', agg='EFI - EBA', level=1, hide0=True),
]

# ── Modelo EBITDA y flujo de caja libre ──────────────────────────────────────
EBITDA_SUB = '-ingreso_operacional - costo - gasto_operacional + DEPRECIACION'
EB = [
    L('ROP', 'RESULTADO OPERATIVO', level=0, children=[
        L('VEN', 'Ventas netas', '-ingreso_operacional'),
        L('COSK', 'Costo de ventas', 'costo', cost=True),
        L('EBI', 'EBITDA', EBITDA_SUB, gb=False),
        L('MEB', 'Margen EBITDA (%)', agg='EBI / VEN * 100', fig='percentage'),
        L('DIAS', 'Días del período', 'dias', gb=False, fig='integer'),
        L('VAN', 'Ventas anualizadas', '-ingreso_operacional * _anual', gb=False),
        L('EBA', 'EBITDA anualizado', f'({EBITDA_SUB}) * _anual', gb=False),
    ]),
    L('KTR', 'CAPITAL DE TRABAJO AL CIERRE', level=0, children=[
        L('CAR', 'Cartera de clientes', 'CARTERA', BEGIN),
        L('INVK', 'Inventarios', 'INVENTARIOS', BEGIN),
        L('PROK', 'Proveedores', '-PROVEEDORES', BEGIN),
        L('KTNO', 'Capital de trabajo neto operativo (KTNO)', agg='CAR + INVK - PROK',
          help='Cartera + inventarios − proveedores: la plata que la operación tiene atrapada.'),
        L('PKT', 'Productividad del capital de trabajo, PKT (%)', agg='KTNO / VAN * 100', fig='percentage',
          help='Centavos de KTNO por cada peso de ventas anuales. Menos es mejor.'),
        L('PDC', 'Palanca de crecimiento: margen EBITDA / PKT (veces)', agg='MEB / PKT', fig='float',
          help='Mayor que 1: crecer genera caja; menor que 1: crecer demanda caja.'),
        L('DCA', 'Días de cartera', agg='CAR / VEN * DIAS', fig='float'),
        L('DIN', 'Días de inventario', agg='INVK / COSK * DIAS', fig='float'),
        L('DPR', 'Días de proveedores', agg='PROK / COSK * DIAS', fig='float'),
        L('CCE', 'Ciclo de conversión de efectivo (días)', agg='DCA + DIN - DPR', fig='float'),
    ]),
    L('GCJ', 'GENERACIÓN DE CAJA', level=0, children=[
        L('EBI2', 'EBITDA', agg='EBI'),
        L('IMPF', 'Menos: impuesto de renta del período', 'impuesto', cost=True),
        L('VKTN', 'Menos: inversión en KTNO (aumento)', 'CARTERA + INVENTARIOS + PROVEEDORES', cost=True),
        L('CPXK', 'Menos: CAPEX, inversión en activos no corrientes', 'activo_no_corriente + DEPRECIACION', cost=True),
        L('FCL', 'FLUJO DE CAJA LIBRE OPERATIVO', agg='EBI2 - IMPF - VKTN - CPXK'),
        L('CONV', 'Conversión de EBITDA en caja (%)', agg='FCL / EBI2 * 100', fig='percentage'),
    ]),
    L('DEU', 'DEUDA Y COBERTURA', level=0, children=[
        L('DEF', 'Obligaciones financieras y pasivos de largo plazo', '-OBLIG_FIN - pasivo_no_corriente', BEGIN),
        L('CJA', 'Efectivo e inversiones de corto plazo', 'CAJA + INVERSIONES', BEGIN),
        L('DNE', 'Deuda neta', agg='DEF - CJA'),
        L('GFIN', 'Gastos financieros del período', 'GASTOS_FIN', cost=True),
        L('COB', 'Cobertura de intereses: EBITDA / gastos financieros (veces)', agg='EBI / GFIN', fig='float'),
        L('DNEB', 'Deuda neta / EBITDA anualizado (veces)', agg='DNE / EBA', fig='float'),
    ]),
]

REPORTS = [
    dict(key='pl', name='Estado de resultados de gestión', lines=PL, pct=('% ventas', '_inv_ventas', 'ING'),
         date_range=True, opening='previous_month', budgets=True),
    dict(key='bs', name='Estado de situación financiera de gestión', lines=BS, pct=('% activo', '_inv_activo', 'TA'),
         date_range=False, opening='previous_month'),
    dict(key='cf', name='Flujo de efectivo (método indirecto)', lines=CF, pct=None, date_range=True, opening='previous_month'),
    dict(key='ebitda', name='Modelo EBITDA y flujo de caja libre', lines=EB, pct=None, date_range=True,
         opening='previous_month'),
]


def field(name, value, eval_=False):
    if eval_:
        return f'<field name="{name}" eval="{escape(value, {chr(34): "&quot;"})}"/>'
    return f'<field name="{name}">{escape(value)}</field>'


def expression(xid, label, engine, formula, subformula=None, scope=None, fig=None, cost=False, auditable=False):
    parts = [field('label', label), field('engine', engine), field('formula', formula)]
    if subformula:
        parts.append(field('subformula', subformula))
    if scope:
        parts.append(field('date_scope', scope))
    if fig:
        parts.append(field('figure_type', fig))
    if cost:
        parts.append(field('green_on_positive', 'False', True))
    if auditable:
        parts.append(field('auditable', 'True', True))
    return f'<record id="{xid}" model="account.report.expression">' + ''.join(parts) + '</record>'


def line_xml(report, line, depth):
    key = report['key']
    xid = f'gf_{key}_{line["code"].lower()}'
    parts = [field('name', line['name']), field('code', line['code'])]
    if line['level'] is not None:
        parts.append(field('hierarchy_level', str(line['level'])))
    if line['gb']:
        parts += [field('groupby', 'account_id'), field('foldable', 'True', True)]
    if line['hide0']:
        parts.append(field('hide_if_zero', 'True', True))
    exprs = []
    if line['sub'] is not None:
        exprs.append(expression(f'{xid}_balance', 'balance', 'custom', ENGINE, line['sub'], line['scope'], line['fig'],
                                line['cost'], auditable=line['sub'] != 'dias'))
    elif line['agg']:
        exprs.append(expression(f'{xid}_balance', 'balance', 'aggregation', agg_formula(line['agg']),
                                'ignore_zero_division' if line['fig'] in ('float', 'percentage') or '/' in line['agg'] else None,
                                fig=line['fig'], cost=line['cost']))
    if report['pct'] and line['pct'] and (line['sub'] is not None or line['agg']) and not line['fig']:
        _label, inverse, base = report['pct']
        if line['sub'] is not None:
            exprs.append(expression(f'{xid}_pct', 'pct', 'custom', ENGINE, f'({line["sub"]}) * {inverse}', line['scope'],
                                    'percentage'))
        else:
            exprs.append(expression(f'{xid}_pct', 'pct', 'aggregation', f'{line["code"]}.balance / {base}.balance * 100',
                                    'ignore_zero_division', fig='percentage'))
    if exprs:
        parts.append('<field name="expression_ids">' + ''.join(exprs) + '</field>')
    if line['children']:
        parts.append('<field name="children_ids">' + ''.join(line_xml(report, c, depth + 1) for c in line['children'])
                     + '</field>')
    return f'<record id="{xid}" model="account.report.line">' + ''.join(parts) + '</record>'


def report_xml(report):
    key = report['key']
    columns = [f'<record id="gf_{key}_col_balance" model="account.report.column">{field("name", "Valor")}'
               f'{field("expression_label", "balance")}</record>']
    if report['pct']:
        columns.append(f'<record id="gf_{key}_col_pct" model="account.report.column">{field("name", report["pct"][0])}'
                       f'{field("expression_label", "pct")}{field("figure_type", "percentage")}</record>')
    parts = [
        field('name', report['name']),
        field('availability_condition', 'always'),
        field('filter_date_range', str(report['date_range']), True),
        field('filter_period_comparison', 'True', True),
        field('filter_growth_comparison', 'True', True),
        field('filter_analytic', 'True', True),
        field('filter_journals', 'True', True),
        field('filter_unfold_all', 'True', True),
        field('filter_hide_0_lines', 'optional'),
        field('filter_multi_company', 'selector'),
        field('filter_budgets', str(bool(report.get('budgets'))), True),
        field('default_opening_date_filter', report['opening']),
        '<field name="column_ids">' + ''.join(columns) + '</field>',
        '<field name="line_ids">' + ''.join(line_xml(report, line, 0) for line in report['lines']) + '</field>',
    ]
    body = f'<record id="gf_report_{key}" model="account.report">' + ''.join(parts) + '</record>'
    pretty = minidom.parseString(f'<odoo auto_sequence="1">{body}</odoo>').documentElement.toprettyxml(indent='    ')
    return '<?xml version="1.0" encoding="utf-8"?>\n' + pretty


for report in REPORTS:
    path = OUT / f'gf_report_{report["key"]}.xml'
    path.write_text(report_xml(report), encoding='utf-8')
    print(path)
