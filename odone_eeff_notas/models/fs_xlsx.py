# -*- coding: utf-8 -*-
"""Excel output: one sheet per statement, Notas, Balance homologado and Validaciones."""
import io
import re

from odoo.tools import html2plaintext

NUMBER_FORMAT = '#,##0;(#,##0);"-"'
PERCENT_FORMAT = '0.0"%";(0.0"%");"-"'


def _sheet_name(name, used):
    name = re.sub(r'[\[\]\:\*\?\/\\]', ' ', name)[:31].strip() or 'Hoja'
    base, index = name, 2
    while name.lower() in used:
        suffix = ' %s' % index
        name = base[:31 - len(suffix)] + suffix
        index += 1
    used.add(name.lower())
    return name


def generate_xlsx(report):
    import xlsxwriter  # noqa: PLC0415

    data = report._get_presentation_data()
    output = io.BytesIO()
    workbook = xlsxwriter.Workbook(output, {'in_memory': True})
    formats = {
        'title': workbook.add_format({'bold': True, 'font_size': 13}),
        'subtitle': workbook.add_format({'italic': True}),
        'header': workbook.add_format({'bold': True, 'bottom': 1, 'align': 'center', 'text_wrap': True}),
        'text': workbook.add_format({}),
        'bold': workbook.add_format({'bold': True}),
        'number': workbook.add_format({'num_format': NUMBER_FORMAT}),
        'number_bold': workbook.add_format({'num_format': NUMBER_FORMAT, 'bold': True}),
        'number_total': workbook.add_format({'num_format': NUMBER_FORMAT, 'bold': True, 'top': 1, 'bottom': 6}),
        'percent': workbook.add_format({'num_format': PERCENT_FORMAT}),
        'percent_bold': workbook.add_format({'num_format': PERCENT_FORMAT, 'bold': True}),
        'wrap': workbook.add_format({'text_wrap': True, 'valign': 'top'}),
        'center': workbook.add_format({'align': 'center'}),
    }
    used = set()
    company = data['company']

    def write_header(sheet, title, heading):
        sheet.write(0, 0, company.name, formats['title'])
        sheet.write(1, 0, 'NIT %s' % (company.vat or ''))
        sheet.write(2, 0, title, formats['title'])
        if heading:
            sheet.write(3, 0, heading)
        sheet.write(4, 0, data['currency_legend'], formats['subtitle'])
        return 6

    for statement in data['statements']:
        sheet = workbook.add_worksheet(_sheet_name(statement['statement'].code or statement['title'], used))
        row = write_header(sheet, statement['title'], statement['heading'])
        sheet.set_column(0, 0, 55)
        if statement['equity']:
            matrix = statement['equity']
            sheet.set_column(1, len(matrix['columns']), 18)
            for block in matrix['blocks']:
                sheet.write(row, 0, block['period'], formats['header'])
                for col, label in enumerate(matrix['columns'], 1):
                    sheet.write(row, col, label, formats['header'])
                row += 1
                for line in block['rows']:
                    bold = line['row_type'] in ('opening', 'closing')
                    sheet.write(row, 0, line['label'], formats['bold' if bold else 'text'])
                    for col, value in enumerate(line['values'], 1):
                        sheet.write_number(row, col, value or 0.0, formats['number_bold' if bold else 'number'])
                    row += 1
                row += 1
            continue
        periods = statement['periods']
        sheet.set_column(1, 1, 8)
        sheet.set_column(2, 1 + len(periods) + 2, 17)
        headers = ['', 'Nota'] + periods + (['Variación $', 'Variación %'] if statement['show_variation'] else [])
        for col, label in enumerate(headers):
            sheet.write(row, col, label, formats['header'])
        sheet.freeze_panes(row + 1, 1)
        row += 1
        for line in statement['lines']:
            style = line['style']
            sheet.write(row, 0, ('    ' * (line['indent'] or 0)) + (line['name'] if line['line_type'] != 'blank' else ''),
                        formats['bold'] if style in ('bold', 'total') else formats['text'])
            sheet.write(row, 1, line['notes'], formats['center'])
            if line['line_type'] not in ('title', 'blank'):
                number_format = formats['number_total' if style == 'total' else 'number_bold' if style == 'bold' else 'number']
                for col, value in enumerate(line['values'], 2):
                    sheet.write_number(row, col, value or 0.0, number_format)
                if statement['show_variation']:
                    col = 2 + len(periods)
                    sheet.write_number(row, col, line['raw_variation'] or 0.0, number_format)
                    if line['raw_variation_pct'] is not None:
                        sheet.write_number(row, col + 1, line['raw_variation_pct'], formats['percent'])
            row += 1

    # Notes
    sheet = workbook.add_worksheet(_sheet_name('Notas', used))
    row = write_header(sheet, 'Notas a los estados financieros', '')
    sheet.set_column(0, 0, 60)
    sheet.set_column(1, len(data['periods']) + 2, 17)
    for note in data['notes']:
        sheet.write(row, 0, 'Nota %s. %s' % (note['number'], note['title']), formats['title'])
        row += 1
        if note['policy']:
            sheet.write(row, 0, 'Política contable: %s' % html2plaintext(note['policy']), formats['wrap'])
            row += 1
        if note['text']:
            sheet.write(row, 0, html2plaintext(note['text']), formats['wrap'])
            row += 1
        if note['figures'] and note['details']:
            headers = [''] + data['periods'] + (['Variación $', 'Variación %'] if note['show_variation'] else [])
            for col, label in enumerate(headers):
                sheet.write(row, col, label, formats['header'])
            row += 1
            for detail in note['details']:
                sheet.write(row, 0, detail['label'])
                for col, value in enumerate(detail['values'], 1):
                    sheet.write_number(row, col, value or 0.0, formats['number'])
                if note['show_variation']:
                    col = 1 + len(detail['values'])
                    sheet.write_number(row, col, detail['raw_variation'] or 0.0, formats['number'])
                    if detail['raw_variation_pct'] is not None:
                        sheet.write_number(row, col + 1, detail['raw_variation_pct'], formats['percent'])
                row += 1
            sheet.write(row, 0, 'Total', formats['bold'])
            for col, value in enumerate(note['totals'], 1):
                sheet.write_number(row, col, value or 0.0, formats['number_total'])
            if note['show_variation']:
                col = 1 + len(note['totals'])
                sheet.write_number(row, col, note['raw_variation'] or 0.0, formats['number_total'])
                if note['raw_variation_pct'] is not None:
                    sheet.write_number(row, col + 1, note['raw_variation_pct'], formats['percent_bold'])
            row += 1
        row += 1

    # Mapped trial balance (in pesos, with filters)
    sheet = workbook.add_worksheet(_sheet_name('Balance homologado', used))
    periods = data['periods']
    headers = ['Cuenta', 'Nombre', 'Clasificación', 'Sección', 'Nota', 'Detalle'] + [
        'Saldo %s' % label for label in periods] + ['Natural %s' % label for label in periods]
    for col, label in enumerate(headers):
        sheet.write(0, col, label, formats['header'])
    sections = dict(report.env['odone.fs.classification']._fields['section'].selection)
    row = 1
    for balance in report.balance_ids:
        values = [balance.account_code, balance.account_name or '', balance.classification_id.name or 'SIN HOMOLOGAR',
                  sections.get(balance.section, ''), balance.note_id.number or '', balance.detail or '']
        for col, value in enumerate(values):
            sheet.write(row, col, value)
        col = len(values)
        for index in range(len(periods)):
            sheet.write_number(row, col + index, balance['balance_%s' % (index + 1)], formats['number'])
            sheet.write_number(row, col + len(periods) + index, balance['natural_%s' % (index + 1)], formats['number'])
        row += 1
    sheet.autofilter(0, 0, max(row - 1, 1), len(headers) - 1)
    sheet.freeze_panes(1, 2)
    sheet.set_column(0, 0, 12)
    sheet.set_column(1, 2, 40)
    sheet.set_column(3, 5, 16)
    sheet.set_column(6, len(headers), 17)

    # Checks
    sheet = workbook.add_worksheet(_sheet_name('Validaciones', used))
    severities = dict(report.env['odone.fs.report.issue']._fields['severity'].selection)
    headers = ['Severidad', 'Mensaje', 'Período', 'Cuenta', 'Valor / diferencia', 'Izquierda', 'Derecha']
    for col, label in enumerate(headers):
        sheet.write(0, col, label, formats['header'])
    for row, issue in enumerate(report.issue_ids, 1):
        sheet.write(row, 0, severities.get(issue.severity, ''))
        sheet.write(row, 1, issue.name)
        sheet.write(row, 2, issue.period_label or '')
        sheet.write(row, 3, issue.account_code or '')
        sheet.write_number(row, 4, issue.amount or 0.0, formats['number'])
        if issue.category == 'check':
            sheet.write_number(row, 5, issue.left_value, formats['number'])
            sheet.write_number(row, 6, issue.right_value, formats['number'])
    sheet.autofilter(0, 0, max(len(report.issue_ids), 1), len(headers) - 1)
    sheet.set_column(0, 0, 12)
    sheet.set_column(1, 1, 80)
    sheet.set_column(2, 6, 17)

    workbook.close()
    return output.getvalue()
