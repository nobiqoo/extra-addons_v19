# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class WkStudentPostponeWizard(models.TransientModel):
    """Aplazar estudiante (requerimiento "Estados académicos", 2.7-2.9).

    El propio formulario de este asistente -con el Motivo obligatorio y los
    botones Confirmar/Cancelar- es la ventana de confirmación que pide el
    requerimiento; no hace falta un paso de confirmación adicional encima.
    """

    _name = 'wk.school.colombo.student.postpone.wizard'
    _description = 'Aplazar estudiante'

    student_id = fields.Many2one('student.student', required=True)
    reason = fields.Text(string="Motivo", required=True)

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        active_id = self.env.context.get('active_id')
        if active_id and self.env.context.get('active_model') == 'student.student':
            res['student_id'] = active_id
        return res

    def action_confirm(self):
        """Requerimiento 2.7/2.16: solo un usuario autorizado puede aplazar."""
        self.ensure_one()
        if not self.env.user.has_group(
                'wk_school_management.wk_school_management_officer_group'):
            raise UserError(_(
                "Solo un usuario autorizado (Officer o Admin) puede aplazar "
                "a un estudiante."))
        student = self.student_id
        # Evita un segundo aplazamiento (y su aviso contable duplicado) por
        # doble clic o por una ventana abierta desde antes del primero.
        if student.academic_status in ('postponed', 'withdrawn'):
            raise UserError(_(
                "El estudiante ya se encuentra %(status)s.",
                status=dict(student._fields['academic_status'].selection)[
                    student.academic_status].lower()))
        student._wk_log_academic_status_change(
            'postponed', change_type='manual', reason=self.reason)
        student.academic_status = 'postponed'
        # Se retira de las clases vigentes: deja de aparecer en el
        # Consolidado, conservando su historial.
        classes = student._wk_leave_classes()
        student.message_post(body=_(
            "Estudiante aplazado. Motivo: %(reason)s", reason=self.reason)
            + (_(" Se retiró de las clases: %(classes)s.",
                 classes=", ".join(classes.mapped('display_name')))
               if classes else ""))
        student._wk_schedule_accounting_activity(self.reason)
        return {'type': 'ir.actions.act_window_close'}
