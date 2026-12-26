# -*- coding: utf-8 -*-
"""Reportes académicos del Consolidado de notas (subtarea 8, 2.12).

Los tres reportes (Midterm, Final y Class List) leen siempre la
información ya consolidada -snapshot congelado si el corte está
confirmado, cálculo en vivo si todavía no- sin requerir que el usuario
calcule nada manualmente. Midterm solo aplica a estructuras de 2 cortes.
"""
from odoo import fields, models, _
from odoo.exceptions import UserError


class GradeConsolidatedMidtermReport(models.AbstractModel):
    _name = 'report.wk_school_colombo.report_grade_midterm_document'
    _description = "Reporte Midterm del Consolidado de notas"

    def _get_report_values(self, docids, data=None):
        consolidated = self.env['wk.school.colombo.grade.consolidated'].browse(docids)
        if consolidated.filtered(lambda c: c.cuts_count != '2'):
            raise UserError(_(
                "El Reporte Midterm solo aplica a estructuras de 2 cortes."))
        return {
            'doc_ids': docids,
            'doc_model': 'wk.school.colombo.grade.consolidated',
            'docs': consolidated,
            'wk_cut': 'midterm',
        }


class GradeConsolidatedFinalReport(models.AbstractModel):
    _name = 'report.wk_school_colombo.report_grade_final_document'
    _description = "Reporte Final del Consolidado de notas"

    def _get_report_values(self, docids, data=None):
        consolidated = self.env['wk.school.colombo.grade.consolidated'].browse(docids)
        return {
            'doc_ids': docids,
            'doc_model': 'wk.school.colombo.grade.consolidated',
            'docs': consolidated,
            'wk_cut': 'final',
        }


class PerformanceDistributionReport(models.AbstractModel):
    """Reporte de Distribución por Desempeño (2.5).

    Agrupa a los estudiantes de la clase por rango de desempeño (sobre la
    Final Grade ya consolidada), en el mismo orden de los rangos activos de
    la Escala (de mayor a menor Nota mínima). Los estudiantes sin rango
    (resultado pendiente, línea incompleta) quedan en un grupo aparte "Sin
    clasificar" al final.
    """
    _name = 'report.wk_school_colombo.report_performance_distribution'
    _description = "Reporte de Distribución por Desempeño"

    def _get_report_values(self, docids, data=None):
        consolidated = self.env['wk.school.colombo.grade.consolidated'].browse(docids)
        groups = []
        for doc in consolidated:
            lines = doc.line_ids
            total = len(lines)
            ranges = doc.grading_scale_id.performance_range_ids.filtered(
                'active').sorted(key=lambda r: r.min_grade, reverse=True)
            doc_groups = []
            classified = self.env['wk.school.colombo.grade.consolidated.line']
            for rng in ranges:
                group_lines = lines.filtered(
                    lambda l, code=rng.code: l.performance_range_code == code)
                classified |= group_lines
                doc_groups.append({
                    'code': rng.code,
                    'name': rng.name,
                    'count': len(group_lines),
                    'pct': (len(group_lines) / total * 100.0) if total else 0.0,
                    'lines': group_lines.sorted(key=lambda l: l.final_grade, reverse=True),
                })
            unclassified = lines - classified
            if unclassified:
                doc_groups.append({
                    'code': False,
                    'name': _("Sin clasificar"),
                    'count': len(unclassified),
                    'pct': (len(unclassified) / total * 100.0) if total else 0.0,
                    'lines': unclassified.sorted(key=lambda l: l.student_id.name or ''),
                })
            groups.append((doc.id, doc_groups))
        return {
            'doc_ids': docids,
            'doc_model': 'wk.school.colombo.grade.consolidated',
            'docs': consolidated,
            'wk_groups': dict(groups),
        }


class ClassListReport(models.AbstractModel):
    """Class List / Listado del Módulo (Ajuste y ampliación de Reportes
    Académicos): mismo reporte que el Consolidado ya usaba (botones
    todos/Pass/Fail), ampliado con columnas opcionales (Notas, Factura,
    Teléfono, Celular, Correo electrónico) controladas por el nuevo wizard
    de Informes → Hoja de calificaciones → "Generar Class List". Sin
    columnas adicionales, el PDF es la lista básica (Código/Estudiante/
    Firma) que ya imprimían esos botones.
    """
    _name = 'report.wk_school_colombo.report_class_list_document'
    _description = "Class List"

    def _get_report_values(self, docids, data=None):
        data = data or {}
        # Los botones "Class List (todos/Pass/Fail)" llaman a report_action
        # con un `data` no vacío (la variante), lo que hace que el cliente
        # web omita el id en la URL de descarga (ver _wk_print_class_list en
        # models/grade_consolidated.py) y `docids` llegue vacío: se usa el
        # id que se guardó dentro de `data` como respaldo.
        docids = docids or data.get('consolidated_ids')
        consolidated = self.env['wk.school.colombo.grade.consolidated'].browse(docids)
        variant = data.get('variant', 'all')
        cut = data.get('cut') or 'final'
        # Sesión 3 Colombo, punto 2: el PDF puede traer varias clases, cada
        # una en su propia página con sus estudiantes, su corte y las
        # observaciones que se hicieron en esa clase.
        lines_by_doc, cut_by_doc, obs_by_doc = {}, {}, {}
        Observation = self.env['wk.school.colombo.observation']
        for doc in consolidated:
            lines = doc.line_ids
            if variant == 'pass':
                lines = lines.filtered(lambda l: l.result == 'pass')
            elif variant == 'fail':
                lines = lines.filtered(lambda l: l.result == 'fail')
            lines_by_doc[doc.id] = lines.sorted(key=lambda l: l.student_id.name or '')
            cut_by_doc[doc.id] = cut if doc.cuts_count == '2' else 'final'
            texts = {}
            for obs in Observation.search(
                    [('school_class_id', '=', doc.populate_class_id.id),
                     ('student_id', 'in', lines.student_id.ids)],
                    order='create_date asc'):
                texts.setdefault(obs.student_id.id, []).append(obs.comment)
            obs_by_doc[doc.id] = {k: ' | '.join(v) for k, v in texts.items()}
        return {
            'doc_ids': docids,
            'doc_model': 'wk.school.colombo.grade.consolidated',
            'docs': consolidated,
            'wk_lines_by_doc': lines_by_doc,
            'wk_cut_by_doc': cut_by_doc,
            'wk_obs_by_doc': obs_by_doc,
            'wk_variant': variant,
            'wk_cut': cut,
            'wk_show_grades': bool(data.get('show_grades')),
            'wk_show_invoice': bool(data.get('show_invoice')),
            'wk_show_phone': bool(data.get('show_phone')),
            'wk_show_mobile': bool(data.get('show_mobile')),
            'wk_show_email': bool(data.get('show_email')),
            'wk_generated': fields.Datetime.context_timestamp(
                self, fields.Datetime.now()).strftime('%Y-%m-%d %H:%M:%S'),
        }


class GradeIndividualReport(models.AbstractModel):
    """Reporte Individual del Estudiante (Ajuste y ampliación de Reportes
    Académicos): combina Midterm y Final en un solo documento cuando la
    Escala usa 2 cortes (los reportes Midterm/Final de arriba siguen
    existiendo por separado para el Consolidado; este es el que se imprime
    desde Informes → Boleta de calificaciones → "Imprimir Reporte
    Individual", vía binding_model_id sobre wk.student.subjects). Lee
    siempre la información ya consolidada, sin recalcular nada.
    """
    _name = 'report.wk_school_colombo.report_grade_individual_document'
    _description = "Reporte Individual del Estudiante"

    def _get_report_values(self, docids, data=None):
        subjects = self.env['wk.student.subjects'].browse(docids)
        missing = subjects.filtered(lambda s: not s.consolidated_line_ids)
        if missing:
            raise UserError(_(
                "Los siguientes registros no tienen Consolidado de notas: "
                "%s") % ", ".join(missing.mapped('display_name')))
        return {
            'doc_ids': docids,
            'doc_model': 'wk.student.subjects',
            'docs': subjects,
        }
