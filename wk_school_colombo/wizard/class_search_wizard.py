# -*- coding: utf-8 -*-
"""Consulta y listados de clases ofertadas con filtros (sesión 3 Colombo,
punto 2: "Agregar los filtros para las búsquedas").

Reemplaza el flujo de una sola clase de la pantalla «Reporte oficial de
calificaciones de la clase»: todos los filtros son opcionales («Todos» =
vacío), así que se puede consultar sin elegir Nivel ni Clase. Al consultar:

1. se identifican las Clases ofertadas que cumplen los filtros,
2. se consultan los estudiantes inscritos en cada una, y
3. se muestran agrupados por clase (y nivel) con sus datos y calificaciones.

«Generar PDF» imprime el Class List en hoja horizontal con un grupo por
clase (programa, nivel, docente, horario y sede) y las observaciones de cada
estudiante en esa clase (report/grade_consolidated_report.xml).
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.student_enrollment import POPULATION_TYPE_SELECTION


class WkSchoolColomboClassSearchWizard(models.TransientModel):
    _name = 'wk.school.colombo.class.search.wizard'
    _description = "Consulta y listados de clases ofertadas"

    # -- Filtros (todos opcionales: vacío = «Todos») ------------------------
    teacher_id = fields.Many2one(
        'hr.employee', string="Docente", domain="[('is_teacher', '=', True)]",
        help="Vacío: consulta sin seleccionar docente. Incluye clases donde "
             "es docente principal o secundario.")
    sede_id = fields.Many2one('wk.school.colombo.sede', string="Sede")
    modality_id = fields.Many2one(
        'wk.school.colombo.class.modality', string="Programa")
    population_type = fields.Selection(
        POPULATION_TYPE_SELECTION, string="Tipo de población",
        help="Clases con estudiantes inscritos de ese tipo de población.")
    timeslot_id = fields.Many2one(
        'wk.class.timeslot', string="Horario",
        help="Bloque horario específico de la clase.")
    academic_year_id = fields.Many2one(
        'wk.academic.year', string="Periodo")
    grade_id = fields.Many2one('wk.school.grade', string="Nivel")
    populate_class_id = fields.Many2one('wk.school.class', string="Clase ofertada")
    only_active = fields.Boolean(string="Solo clases activas", default=True)

    # -- Columnas del PDF ----------------------------------------------------
    cut = fields.Selection([
        ('midterm', "Midterm"), ('final', "Final"),
    ], string="Calificación", default='final', required=True,
        help="Solo aplica a clases con Escala de 2 cortes; en las demás se "
             "usa siempre el resultado Final.")
    show_grades = fields.Boolean(string="Notas (componentes académicos)")
    show_invoice = fields.Boolean(string="Factura")
    show_phone = fields.Boolean(string="Teléfono")
    show_mobile = fields.Boolean(string="Celular")
    show_email = fields.Boolean(string="Correo electrónico")

    # -- Resultado -----------------------------------------------------------
    class_ids = fields.Many2many(
        'wk.school.class', string="Clases encontradas",
        compute='_compute_class_ids')
    class_count = fields.Integer(
        string="Clases encontradas", compute='_compute_class_ids')
    info = fields.Char(string="Aviso", compute='_compute_class_ids')
    result_line_ids = fields.One2many(
        'wk.school.colombo.class.search.line', 'wizard_id',
        string="Estudiantes por clase")

    def _wk_class_domain(self):
        self.ensure_one()
        domain = []
        if self.only_active:
            domain.append(('is_active_class', '=', True))
        if self.populate_class_id:
            domain.append(('id', '=', self.populate_class_id.id))
        if self.teacher_id:
            domain += ['|', ('teacher_id', '=', self.teacher_id.id),
                       ('teacher_ids', 'in', self.teacher_id.id)]
        if self.sede_id:
            domain.append(('sede_id', '=', self.sede_id.id))
        if self.modality_id:
            domain.append(('modality_id', '=', self.modality_id.id))
        if self.academic_year_id:
            domain.append(('academic_year_id', '=', self.academic_year_id.id))
        if self.grade_id:
            domain.append(('grade_id', '=', self.grade_id.id))
        if self.timeslot_id:
            domain.append(('weekly_schedule_ids.timeslot_id', '=', self.timeslot_id.id))
        if self.population_type:
            domain.append((
                'student_ids.enrollment_id.population_type', '=',
                self.population_type))
        return domain

    def _wk_find_classes(self):
        """Clases que cumplen los filtros, ordenadas por Nivel y nombre."""
        self.ensure_one()
        classes = self.env['wk.school.class'].search(self._wk_class_domain())
        return classes.sorted(key=lambda c: (c.grade_id.name or '', c.name or '', c.id))

    @api.depends('teacher_id', 'sede_id', 'modality_id', 'population_type',
                 'timeslot_id', 'academic_year_id', 'grade_id',
                 'populate_class_id', 'only_active')
    def _compute_class_ids(self):
        for wizard in self:
            classes = wizard._wk_find_classes()
            wizard.class_ids = classes
            wizard.class_count = len(classes)
            no_scale = classes.filtered(lambda c: not c.grading_scale_id)
            wizard.info = (
                _("%(n)s clase(s) sin Estructura de calificación no salen en el PDF.",
                  n=len(no_scale)) if no_scale else False)

    # ------------------------------------------------------------------
    def _wk_reopen(self):
        return {
            'type': 'ir.actions.act_window',
            'name': _("Consulta y listados de clases"),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }

    def action_search(self):
        """Consulta: arma la lista de estudiantes agrupada por clase."""
        self.ensure_one()
        classes = self._wk_find_classes()
        Line = self.env['wk.school.colombo.class.search.line']
        consolidated_lines = self.env['wk.school.colombo.grade.consolidated.line'].search([
            ('consolidated_id.populate_class_id', 'in', classes.ids)])
        by_subject = {l.student_subject_id.id: l for l in consolidated_lines}
        observations = self.env['wk.school.colombo.observation'].search([
            ('school_class_id', 'in', classes.ids)])
        obs_by_key = {}
        for obs in observations.sorted('create_date'):
            obs_by_key.setdefault(
                (obs.school_class_id.id, obs.student_id.id), []).append(obs.comment)

        vals_list = []
        for klass in classes:
            for subject in klass.student_ids.sorted(lambda s: s.student_id.name or ''):
                line = by_subject.get(subject.id)
                vals_list.append({
                    'wizard_id': self.id,
                    'class_id': klass.id,
                    'student_id': subject.student_id.id,
                    'final_grade': line.final_grade if line else 0.0,
                    'result': line.result if line else False,
                    'observations': ' | '.join(
                        obs_by_key.get((klass.id, subject.student_id.id), [])),
                })
        self.result_line_ids.unlink()
        Line.create(vals_list)
        return self._wk_reopen()

    def action_generate_pdf(self):
        """Class List en horizontal: un grupo por clase encontrada."""
        self.ensure_one()
        classes = self._wk_find_classes()
        if not classes:
            raise UserError(_("No hay clases ofertadas que cumplan los filtros."))
        printable = classes.filtered('grading_scale_id')
        if not printable:
            raise UserError(_(
                "Las clases encontradas no tienen Estructura de calificación "
                "aplicada (botón \"Aplicar estructura de calificación\" en la "
                "Clase ofertada), así que no se pueden imprimir."))
        consolidated = self.env['wk.school.colombo.grade.consolidated']
        for klass in printable:
            consolidated |= klass._wk_get_or_create_consolidated()
        return consolidated._wk_print_class_list(
            variant='all', cut=self.cut, show_grades=self.show_grades,
            show_invoice=self.show_invoice, show_phone=self.show_phone,
            show_mobile=self.show_mobile, show_email=self.show_email)


class WkSchoolColomboClassSearchLine(models.TransientModel):
    _name = 'wk.school.colombo.class.search.line'
    _description = "Estudiante por clase (consulta de listados)"
    _order = 'class_id, id'

    wizard_id = fields.Many2one(
        'wk.school.colombo.class.search.wizard', required=True, ondelete='cascade')
    class_id = fields.Many2one('wk.school.class', string="Clase ofertada")
    grade_id = fields.Many2one(related='class_id.grade_id', string="Nivel")
    modality_id = fields.Many2one(related='class_id.modality_id', string="Programa")
    teacher_id = fields.Many2one(related='class_id.teacher_id', string="Docente")
    sede_id = fields.Many2one(related='class_id.sede_id', string="Sede")
    schedule = fields.Char(related='class_id.weekly_schedule_summary', string="Horario")
    student_id = fields.Many2one('student.student', string="Estudiante")
    vat = fields.Char(related='student_id.partner_id.vat', string="Identificación")
    final_grade = fields.Float(string="Nota final")
    result = fields.Selection([
        ('pass', 'Aprobado'), ('fail', 'Reprobado'), ('pending', 'Pendiente'),
    ], string="Resultado")
    observations = fields.Text(string="Observaciones")
