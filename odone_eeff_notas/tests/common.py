# -*- coding: utf-8 -*-
import base64
import io

from odoo.fields import Date

HOMO_ROWS = [
    # Código, Nombre, Rubro, Clasificación, Nota, Detalle, Orden
    ('11', 'Disponible', 'Activo corriente', 'Efectivo y equivalentes de efectivo', 3, 'Bancos', 2),
    ('1105', 'Caja', 'Activo corriente', 'Efectivo y equivalentes de efectivo', 3, 'Caja', 1),
    ('13', 'Deudores', 'Activo corriente', 'Deudores comerciales', 4, 'Clientes', 1),
    ('15', 'Propiedades', 'Activo no corriente', 'Propiedades, planta y equipo', 5, 'Maquinaria', 1),
    ('1592', 'Depreciación acumulada', 'Activo no corriente', 'Propiedades, planta y equipo', 5,
     'Depreciación acumulada', 2),
    ('21', 'Obligaciones financieras', 'Pasivo corriente', 'Obligaciones financieras', 6, 'Bancos nacionales', 1),
    ('22', 'Proveedores', 'Pasivo corriente', 'Proveedores', 7, 'Proveedores nacionales', 1),
    ('31', 'Capital', 'Patrimonio', 'Capital social', 8, 'Capital suscrito y pagado', 1),
    ('36', 'Resultados del ejercicio', 'Patrimonio', 'Resultados acumulados', 9, 'Resultados', 1),
    ('37', 'Resultados de ejercicios anteriores', 'Patrimonio', 'Resultados acumulados', 9, 'Resultados', 1),
    ('41', 'Ingresos operacionales', 'Ingresos', 'Ingresos de actividades ordinarias', 10, 'Ventas', 1),
    ('51', 'Gastos de administración', 'Gastos', 'Gastos de administración', 11, 'Generales', 1),
    ('5160', 'Depreciaciones', 'Gastos', 'Gastos de administración', 11, 'Depreciación', 2),
    ('61', 'Costo de ventas', 'Costos', 'Costo de ventas', 12, 'Costo de mercancía', 1),
]
NOTE_ROWS = [
    # Número, Título, Tipo, Texto base, Política, Instrucciones IA
    (3, 'Efectivo y equivalentes de efectivo', 'Con cifras',
     'El efectivo al {fecha_corte} fue {total_actual} con una variación de {variacion_pct}.',
     'Incluye caja y bancos.', 'Menciona la liquidez.'),
    (20, 'Inventarios', 'Con cifras', '', '', ''),
]
# debit - credit, in thousands of pesos * 1000
TRIAL_2024 = {
    '110505': 100, '130505': 50, '152405': 200, '159205': -20, '220505': -60, '210505': -100,
    '310505': -100, '413505': -400, '510506': 150, '516015': 20, '613505': 160,
}
TRIAL_2025 = {
    '110505': 150, '111005': 30, '130505': 80, '152405': 260, '159205': -45, '220505': -90, '210505': -120,
    '310505': -100, '360505': -70, '413505': -600, '510506': 220, '516015': 25, '613505': 260,
}
FACTOR = 1000


def make_xlsx(sheets):
    """{sheet name: [rows]} -> base64 xlsx."""
    import openpyxl  # noqa: PLC0415
    workbook = openpyxl.Workbook()
    workbook.remove(workbook.active)
    for name, rows in sheets.items():
        sheet = workbook.create_sheet(name)
        for row in rows:
            sheet.append(list(row))
    output = io.BytesIO()
    workbook.save(output)
    return base64.b64encode(output.getvalue())


def homo_file(extra_rows=()):
    return make_xlsx({
        'Instrucciones': [('Plantilla de homologación',)],
        'homo': [('Papel de trabajo',), (), ('Nota', 'Código', 'Nombre', 'Rubro', 'Clasificación', 'Detalle', 'Orden')]
        + [(note, code, name, category, classification, detail, order)
           for code, name, category, classification, note, detail, order in list(HOMO_ROWS) + list(extra_rows)],
        'Notas': [('Número', 'Título', 'Tipo', 'Texto base', 'Política', 'Instrucciones IA')] + NOTE_ROWS,
    })


def trial_file(balances, sheet='BP 2025', with_parents=True):
    rows = [('BALANCE DE PRUEBA',), ('Código cuenta', 'Nombre de la cuenta', 'Débito', 'Crédito', 'Saldo final')]
    for code, amount in sorted(balances.items()):
        amount *= FACTOR
        if with_parents:
            # a parent account that duplicates the balance: must be discarded
            rows.append((code[:4], 'Mayor %s' % code[:4], 0, 0, amount))
        rows.append((code, 'Cuenta %s' % code, max(amount, 0), max(-amount, 0), amount))
    return make_xlsx({sheet: rows})


class EeffCommon:

    @classmethod
    def _create_template(cls, extra_rows=()):
        template = cls.env['odone.fs.template'].create({'name': 'EEFF prueba', 'company_id': cls.env.company.id})
        cls.env['odone.fs.import.mapping'].create({
            'template_id': template.id, 'file': homo_file(extra_rows), 'file_name': 'homo.xlsx',
            'create_standard': True,
        }).action_import()
        return template

    @classmethod
    def _create_excel_report(cls, template, trials=(TRIAL_2025, TRIAL_2024)):
        report = cls.env['odone.fs.report'].create({
            'name': 'EEFF 2025', 'template_id': template.id, 'date_to': Date.to_date('2025-12-31'),
            'comparative_count': '1', 'source': 'excel',
        })
        for period, balances in zip(report._get_periods(), trials):
            cls.env['odone.fs.import.balance'].create({
                'report_id': report.id, 'period_id': period.id, 'file': trial_file(balances),
                'file_name': 'balance.xlsx', 'detail_only': True,
            }).action_import()
        return report

    def _line(self, report, code):
        return report.line_ids.filtered(lambda l: l.code == code)

    def _issues(self, report, severity):
        return report.issue_ids.filtered(lambda i: i.severity == severity)
