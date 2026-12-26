# -*- coding: utf-8 -*-

from odoo import models, fields, _
from odoo.tools import format_date

from ..models.project_capacity_week import LOAD_STATUS_SELECTION


class ProjectOccupancyXlsx(models.AbstractModel):
    _name = 'report.project_odone.report_project_occupancy_xlsx'
    _inherit = 'report.report_xlsx.abstract'
    _description = 'Informe de ocupación (Excel)'

    def generate_xlsx_report(self, workbook, data, reports):
        base = {'font_name': 'Arial', 'font_size': 10, 'valign': 'vcenter'}
        formats = {
            'title': workbook.add_format({**base, 'font_size': 14, 'bold': True, 'font_color': '#1C4587'}),
            'note': workbook.add_format({**base, 'italic': True, 'font_color': '#666666'}),
            'header': workbook.add_format({
                **base, 'bold': True, 'font_color': '#FFFFFF', 'bg_color': '#1C4587',
                'align': 'center', 'text_wrap': True, 'border': 1,
            }),
            'text': workbook.add_format({**base, 'border': 1, 'indent': 1}),
            'hours': workbook.add_format({**base, 'border': 1, 'num_format': '#,##0.0'}),
            'int': workbook.add_format({**base, 'border': 1, 'num_format': '0'}),
            'percent': workbook.add_format({**base, 'border': 1, 'num_format': '0%'}),
            'datetime': workbook.add_format({**base, 'border': 1, 'num_format': 'dd/mm/yyyy hh:mm'}),
            'total': workbook.add_format({**base, 'border': 1, 'bold': True, 'bg_color': '#E8EEF7'}),
            'total_hours': workbook.add_format({
                **base, 'border': 1, 'bold': True, 'bg_color': '#E8EEF7', 'num_format': '#,##0.0',
            }),
            'link': workbook.add_format({**base, 'border': 1, 'font_color': '#1155CC', 'underline': 1}),
            'person': workbook.add_format({
                **base, 'font_size': 12, 'bold': True, 'font_color': '#1C4587', 'bg_color': '#CFDDF2', 'border': 1,
            }),
            'person_note': workbook.add_format({**base, 'border': 1, 'bg_color': '#F3F6FB', 'text_wrap': True}),
            'empty': workbook.add_format({**base, 'border': 1, 'italic': True, 'font_color': '#666666'}),
            'alert': workbook.add_format({'font_color': '#C00000', 'bold': True}),
        }
        for report in reports:
            period = '%s - %s' % (
                format_date(self.env, report.date_from), format_date(self.env, report.date_to),
            )
            lines = report.line_ids.sorted(lambda line: (line.employee_id.name or '').lower())
            summary = workbook.add_worksheet(_('Resumen'))
            detail = workbook.add_worksheet(_('Detalle por tarea'))
            person_rows = self._write_detail(detail, formats, lines, period)
            self._write_summary(summary, formats, report, period, person_rows)

    def _write_cell(self, sheet, formats, row, column, value, format_name):
        """Las celdas de formato 'link' reciben (destino dentro del libro, texto)."""
        cell_format = formats[format_name]
        if value is False or value is None or value == '':
            sheet.write_blank(row, column, None, cell_format)
        elif format_name == 'datetime':
            sheet.write_datetime(row, column, value, cell_format)
        elif format_name == 'text':
            sheet.write_string(row, column, value, cell_format)
        elif format_name == 'link':
            sheet.write_url(row, column, 'internal:%s' % value[0], cell_format, value[1])
        else:
            sheet.write_number(row, column, value, cell_format)

    def _write_header(self, sheet, formats, title, note, columns, header_row):
        """columns: [(título, ancho, formato)]."""
        sheet.set_landscape()
        sheet.fit_to_pages(1, 0)
        sheet.repeat_rows(header_row)
        sheet.write(0, 0, title, formats['title'])
        sheet.write(1, 0, note, formats['note'])
        sheet.set_row(header_row, 30)
        for index, (label, width, _format) in enumerate(columns):
            sheet.set_column(index, index, width)
            sheet.write(header_row, index, label, formats['header'])

    def _write_total(self, sheet, formats, row, label, columns, totals, first, last):
        """totals: {columna: valor}. SUBTOTAL no suma otros subtotales, así que el total general no duplica."""
        for index in range(len(columns)):
            if index in totals:
                letter = chr(ord('A') + index)
                sheet.write_formula(
                    row, index, '=SUBTOTAL(9,%s%d:%s%d)' % (letter, first + 1, letter, last + 1),
                    formats['total_hours'], totals[index],
                )
            else:
                sheet.write(row, index, label if not index else '', formats['total'])

    def _write_summary(self, sheet, formats, report, period, person_rows):
        status_labels = dict(LOAD_STATUS_SELECTION)
        columns = [
            (_('Persona'), 38, 'link'),
            (_('Roles'), 22, 'text'),
            (_('Periodo'), 24, 'text'),
            (_('Horas laborables'), 12, 'hours'),
            (_('Total horas asignadas'), 12, 'hours'),
            (_('Horas cruzadas'), 12, 'hours'),
            (_('Horas ocupadas'), 12, 'hours'),
            (_('Horas disponibles'), 12, 'hours'),
            (_('% ocupación'), 11, 'percent'),
            (_('Estado'), 13, 'text'),
            (_('Festivos (h)'), 11, 'hours'),
            (_('Ausencias (h)'), 11, 'hours'),
            (_('Proyectos'), 10, 'int'),
            (_('Tareas'), 9, 'int'),
            (_('Días libres'), 9, 'int'),
            (_('Cuáles días libres'), 45, 'text'),
            (_('Días con horas libres'), 45, 'text'),
            (_('Horas que no cuentan'), 12, 'hours'),
            (_('Tareas que no cuentan'), 45, 'text'),
        ]
        rows = [[
            ("'%s'!A%d" % (_('Detalle por tarea'), person_rows[line] + 1), line.employee_id.name), line.role_names,
            period, line.work_hours, line.assigned_hours, line.overlap_hours, line.occupied_hours,
            line.available_hours, line.occupancy_rate / 100.0, status_labels.get(line.status), line.holiday_hours,
            line.absence_hours, line.project_count, line.task_count, line.free_day_count, line.free_days,
            line.partial_days, line.ignored_hours, line.ignored_task_names,
        ] for line in report.line_ids]
        header_row = 3
        first, last = header_row + 1, header_row + len(rows)
        self._write_header(
            sheet, formats, report.display_name,
            _('Total asignadas = ocupadas + cruzadas. Las horas cruzadas son las de dos o más tareas al mismo tiempo. '
              'Clic en el nombre para ver las tareas de la persona.'),
            columns, header_row,
        )
        sheet.freeze_panes(first, 1)
        for row, values in enumerate(rows, first):
            for index, value in enumerate(values):
                self._write_cell(sheet, formats, row, index, value, columns[index][2])
        if rows:
            sheet.autofilter(header_row, 0, last, len(columns) - 1)
            self._write_total(sheet, formats, last + 1, _('Total'), columns, {
                index: sum(values[index] for values in rows) for index in (3, 4, 5, 6, 7)
            }, first, last)
            sheet.conditional_format(first, 5, last, 5, {
                'type': 'cell', 'criteria': '>=', 'value': 0.01, 'format': formats['alert'],
            })
            sheet.conditional_format(first, 8, last, 8, {
                'type': 'data_bar', 'bar_color': '#9FC5E8', 'bar_solid': True,
                'min_type': 'num', 'min_value': 0, 'max_type': 'num', 'max_value': 1,
            })

    def _write_detail(self, sheet, formats, lines, period):
        """Una sección por persona: nombre, cifras, tareas en orden de fecha y total. Las tareas se pueden
        contraer. Devuelve la fila donde empieza cada persona."""
        status_labels = dict(LOAD_STATUS_SELECTION)
        columns = [
            (_('Inicio planeado'), 22, 'datetime'),
            (_('Fin planeado'), 18, 'datetime'),
            (_('Horas en el periodo'), 13, 'hours'),
            (_('Horas en cruce'), 13, 'hours'),
            (_('Etapa'), 18, 'text'),
            (_('Código'), 13, 'text'),
            (_('Proyecto'), 38, 'text'),
            (_('Tarea'), 55, 'text'),
            (_('Se cruza con'), 45, 'text'),
        ]
        header_row = 3
        self._write_header(
            sheet, formats, _('Detalle por tarea: %s') % period,
            _('Cada tarea ocupa completo a cada persona asignada. En rojo, las tareas que se cruzan con otra.'),
            columns, header_row,
        )
        sheet.freeze_panes(header_row + 1, 0)
        sheet.outline_settings(symbols_below=False)
        row, last_column, person_rows = header_row + 1, len(columns) - 1, {}
        for line in lines:
            person_rows[line] = row
            sheet.merge_range(row, 0, row, last_column, line.employee_id.name, formats['person'])
            sheet.set_row(row, 20)
            figures = _(
                'Laborables: %(work)g h · Asignadas: %(assigned)g h · Cruzadas: %(overlap)g h · '
                'Ocupadas: %(occupied)g h · Disponibles: %(available)g h · Ocupación: %(rate)d %% · %(status)s'
            ) % {
                'work': round(line.work_hours, 1),
                'assigned': round(line.assigned_hours, 1),
                'overlap': round(line.overlap_hours, 1),
                'occupied': round(line.occupied_hours, 1),
                'available': round(line.available_hours, 1),
                'rate': round(line.occupancy_rate),
                'status': status_labels.get(line.status, ''),
            }
            sheet.merge_range(row + 1, 0, row + 1, last_column, figures, formats['person_note'])
            sheet.merge_range(
                row + 2, 0, row + 2, last_column,
                _('Días libres: %s') % (line.free_days or _('ninguno'))
                + (' · ' + _('Días con horas libres: %s') % line.partial_days if line.partial_days else ''),
                formats['person_note'],
            )
            row += 3
            if line.ignored_task_names:
                sheet.merge_range(
                    row, 0, row, last_column,
                    _('No cuentan por su etiqueta: %(tasks)s (%(hours)g h)') % {
                        'tasks': line.ignored_task_names, 'hours': round(line.ignored_hours, 1),
                    }, formats['person_note'],
                )
                row += 1
            first = row
            for task in line.task_ids.sorted(lambda task: (task.date_start, task.id)):
                values = [
                    fields.Datetime.context_timestamp(task, task.date_start).replace(tzinfo=None),
                    fields.Datetime.context_timestamp(task, task.date_end).replace(tzinfo=None),
                    task.hours, task.overlap_hours, task.stage_id.name, task.task_id.code,
                    task.project_id.name, task.task_id.name, task.overlap_task_names,
                ]
                for index, value in enumerate(values):
                    self._write_cell(sheet, formats, row, index, value, columns[index][2])
                sheet.set_row(row, None, None, {'level': 1})
                row += 1
            if row > first:
                for column in (3, 8):
                    sheet.conditional_format(first, column, row - 1, column, {
                        'type': 'formula', 'criteria': '=$D%d>=0.01' % (first + 1), 'format': formats['alert'],
                    })
                self._write_total(
                    sheet, formats, row, _('Total'), columns, {2: sum(line.task_ids.mapped('hours'))}, first, row - 1)
            else:
                sheet.merge_range(
                    row, 0, row, last_column, _('Sin tareas que cuenten en el periodo.')
                    if line.ignored_task_names else _('Sin tareas planeadas en el periodo.'), formats['empty'])
            # Una fila en blanco separa a cada persona
            row += 2
        if lines:
            self._write_total(
                sheet, formats, row, _('Total general'), columns, {2: sum(lines.task_ids.mapped('hours'))},
                header_row + 1, row - 1)
        return person_rows
