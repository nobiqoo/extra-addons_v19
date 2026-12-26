# -*- coding: utf-8 -*-
from odoo import fields, models, _
from odoo.exceptions import UserError, ValidationError


class ClassTimetable(models.Model):
    """Sesión académica (``wk.class.timetable``).

    Ajustes nov-2026: el docente de una sesión concreta se puede cambiar
    cuando el docente programado no puede impartirla. El cambio solo afecta a
    esa sesión (no al docente principal de la clase ni a las demás sesiones) y
    queda en el chatter de la sesión con el docente anterior, el nuevo, el
    usuario y la fecha y hora (tracking de ``teacher_id``).
    """

    _inherit = 'wk.class.timetable'

    teacher_id = fields.Many2one(tracking=True)

    def write(self, vals):
        if 'teacher_id' in vals:
            self._wk_check_teacher_substitution(vals['teacher_id'])
        return super().write(vals)

    def _wk_check_teacher_substitution(self, teacher_id):
        """Solo un usuario autorizado reemplaza al docente de una sesión, y el
        sustituto debe estar habilitado para impartir la materia de la
        sesión."""
        changing = self.filtered(lambda s: s.teacher_id.id != teacher_id)
        if not changing:
            return
        if not self.env.user.has_group(
                'wk_school_management.wk_school_management_officer_group'):
            raise UserError(_(
                "Solo un usuario autorizado (Officer o Admin) puede cambiar "
                "el docente de una sesión."))
        teacher = self.env['hr.employee'].browse(teacher_id)
        for session in changing:
            if not teacher.is_teacher or (
                    session.subject_id
                    and session.subject_id not in teacher.subject_ids):
                raise ValidationError(_(
                    "El docente %(teacher)s no está habilitado para impartir "
                    "%(subject)s.",
                    teacher=teacher.display_name,
                    subject=session.subject_id.display_name or _("esta sesión")))
