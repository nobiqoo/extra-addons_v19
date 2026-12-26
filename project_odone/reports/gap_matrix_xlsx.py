# -*- coding: utf-8 -*-

from odoo import models
from odoo.tools import html2plaintext


class GapMatrixXlsx(models.AbstractModel):
    _name = 'report.project_odone.report_gap_matrix_xlsx'
    _inherit = 'report.report_xlsx.abstract'
    _description = 'Matriz de Brechas (Gap Analysis)'

    def generate_xlsx_report(self, workbook, data, projects):
        title_format = workbook.add_format({
            'font_name': 'Arial',
            'font_size': 30,
            'bold': True,
            'font_color': '#FFFFFF',
            'bg_color': '#1C4587',
            'align': 'center',
            'valign': 'vcenter',
            'text_wrap': True,
        })
        info_label_format = workbook.add_format({
            'font_name': 'Arial',
            'font_size': 12,
            'bold': True,
            'font_color': '#FFFFFF',
            'bg_color': '#1C4587',
            'align': 'left',
            'valign': 'vcenter',
        })
        info_value_format = workbook.add_format({
            'font_name': 'Arial',
            'font_size': 11,
            'bold': True,
            'font_color': '#FFFFFF',
            'bg_color': '#1C4587',
            'align': 'left',
            'valign': 'vcenter',
            'text_wrap': True,
        })
        header_format = workbook.add_format({
            'font_name': 'Arial',
            'font_size': 12,
            'bold': True,
            'font_color': '#FFFFFF',
            'bg_color': '#999999',
            'align': 'center',
            'valign': 'vcenter',
            'text_wrap': True,
            'border': 1,
        })
        cell_format = workbook.add_format({
            'font_name': 'Arial',
            'font_size': 10,
            'valign': 'top',
            'text_wrap': True,
            'border': 1,
        })

        for project in projects:
            sheet = workbook.add_worksheet('Matriz GAP_V1')

            # Anchos de columna A-G similares a la plantilla
            sheet.set_column('A:A', 10)
            sheet.set_column('B:B', 18)
            sheet.set_column('C:C', 18)
            sheet.set_column('D:D', 35)
            sheet.set_column('E:E', 30)
            sheet.set_column('F:F', 33)
            sheet.set_column('G:G', 30)
            for row in range(4):
                sheet.set_row(row, 17.25)

            # Cabecero: título e información del proyecto
            sheet.merge_range('A1:D4', 'Gap Analysis', title_format)
            info_rows = [
                ('Cliente:', project.partner_id.display_name or ''),
                ('Proyecto:', project.name or ''),
                ('Gerente (s) de Proyecto:', project.user_id.name or ''),
                ('Versión Odoo:', project.implementation_version or ''),
            ]
            for row, (label, value) in enumerate(info_rows):
                sheet.merge_range(row, 4, row, 5, label, info_label_format)
                sheet.write(row, 6, value, info_value_format)

            # Encabezados de columnas (fila 5)
            headers = [
                'ID',
                'Módulo',
                'Proceso',
                'Requerimiento del Cliente',
                'Funcionalidad Estándar Odoo',
                'GAP',
                'Solución Propuesta',
            ]
            for col, header in enumerate(headers):
                sheet.write(4, col, header, header_format)

            # Contenido: tareas con GAP Desarrollo activo
            tasks = self.env['project.task'].search([
                ('project_id', '=', project.id),
                ('gap_development', '=', True),
            ])
            for row, task in enumerate(tasks, start=5):
                sheet.write(row, 0, task.code or '', cell_format)
                sheet.write(row, 1, task.gap_model_id.name or '', cell_format)
                sheet.write(row, 2, task.gap_process_id.name or '', cell_format)
                sheet.write(row, 3, task.name or '', cell_format)
                sheet.write(row, 4, html2plaintext(task.gap_standard_functionality or ''), cell_format)
                sheet.write(row, 5, html2plaintext(task.gap_description or ''), cell_format)
                sheet.write(row, 6, html2plaintext(task.gap_proposed_solution or ''), cell_format)
