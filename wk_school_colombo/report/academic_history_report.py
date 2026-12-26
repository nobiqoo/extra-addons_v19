# -*- coding: utf-8 -*-
"""Reporte PDF del Historial académico del estudiante (tarea 12438): agrupa
por Programa la misma trayectoria consolidada que usa la pantalla (ver
models/academic_history.py), con el detalle de calificaciones de la clase
más reciente y las observaciones generales del estudiante al final -mismo
"formato solicitado" de la tarea-. No reemplaza ni toca el reporte/portal
de transcripción estándar de Webkul (student_transcript_print), que sigue
funcionando igual para quien lo use.
"""
from odoo import models


class AcademicHistoryReport(models.AbstractModel):
    _name = 'report.wk_school_colombo.report_academic_history_document'
    _description = "Historial académico del estudiante"

    def _get_report_values(self, docids, data=None):
        data = data or {}
        # Con `data` no vacío el cliente web no pone el id en la URL: se usa
        # el que viaja dentro de `data` (ver wk_academic_history_pdf_action).
        docids = docids or data.get('student_ids')
        students = self.env['student.student'].browse(docids)
        students._wk_check_academic_history_access()
        wk_data = {}
        # Sesión 3 Colombo, punto 3: si la pantalla manda los registros
        # marcados (wk_subject_ids), el PDF trae solo esos y sus detalles.
        selected = set(data.get('wk_subject_ids') or [])
        for student in students:
            rows = student._wk_academic_history_rows()
            if selected:
                rows = [row for row in rows if row['subject_id'] in selected]
            programs = {}
            for row in rows:
                programs.setdefault(row['program'] or '-', []).append(row)
            wk_data[student.id] = {
                'header': student._wk_academic_history_header(rows),
                'programs': programs,
                'latest': rows[0] if rows else False,
                # Sesión 12-nov-2026: el detalle de calificaciones se imprime
                # de TODAS las clases cursadas, no solo de la más reciente.
                'details': [row for row in rows if row.get('detail')],
                'general_observations': student._wk_academic_history_general_observations(),
            }
        return {
            'doc_ids': docids,
            'doc_model': 'student.student',
            'docs': students,
            'wk_data': wk_data,
        }
