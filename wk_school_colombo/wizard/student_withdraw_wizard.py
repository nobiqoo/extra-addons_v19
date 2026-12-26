# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class WkStudentWithdrawWizard(models.TransientModel):
    """Retirar estudiante (ajustes nov-2026).

    Igual que Aplazar, pide un motivo obligatorio y deja trazabilidad en el
    histórico de estados y en el chatter. Retirado es un estado terminal: no
    existe acción de reactivación y el estudiante no puede volver a
    matricularse (ver student.student._wk_check_student_restriction).
    """

    _name = 'wk.school.colombo.student.withdraw.wizard'
    _description = 'Retirar estudiante'

    student_id = fields.Many2one('student.student', required=True)
    reason = fields.Text(string="Motivo", required=True)
    leave_classes = fields.Boolean(
        string="Retirar de sus clases vigentes", default=True,
        help="Lo saca de las clases en curso: deja de aparecer en el "
             "Consolidado, promedios y ranking. Conserva su historial, notas "
             "y observaciones.")
    close_enrollment = fields.Boolean(
        string="Cerrar la inscripción en curso",
        help="Cierre administrativo: pasa sus inscripciones en borrador o en "
             "curso a Cancelado. No cancela facturas ni elimina pagos.")

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        active_id = self.env.context.get('active_id')
        if active_id and self.env.context.get('active_model') == 'student.student':
            res['student_id'] = active_id
        return res

    def action_confirm(self):
        self.ensure_one()
        if not self.env.user.has_group(
                'wk_school_management.wk_school_management_officer_group'):
            raise UserError(_(
                "Solo un usuario autorizado (Officer o Admin) puede retirar "
                "a un estudiante."))
        student = self.student_id
        if student.academic_status == 'withdrawn':
            raise UserError(_("El estudiante ya se encuentra retirado."))
        student._wk_log_academic_status_change(
            'withdrawn', change_type='manual', reason=self.reason)
        student.academic_status = 'withdrawn'
        details = []
        if self.leave_classes:
            classes = student._wk_leave_classes()
            if classes:
                details.append(_(
                    "Se retiró de las clases: %(classes)s.",
                    classes=", ".join(classes.mapped('display_name'))))
        if self.close_enrollment:
            enrollments = student.enrollment_ids.filtered(
                lambda e: e.state in ('draft', 'progress'))
            for enrollment in enrollments:
                enrollment.message_post(body=_(
                    "Cierre administrativo por retiro del estudiante. "
                    "Motivo: %(reason)s", reason=self.reason))
                enrollment.state = 'cancel'
            if enrollments:
                details.append(_(
                    "Se cerró la inscripción: %(names)s.",
                    names=", ".join(enrollments.mapped('display_name'))))
        student.message_post(body=" ".join(
            [_("Estudiante retirado. Motivo: %(reason)s", reason=self.reason)]
            + details))
        return {'type': 'ir.actions.act_window_close'}
