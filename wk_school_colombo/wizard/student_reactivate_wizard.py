# -*- coding: utf-8 -*-
from odoo import api, fields, models, _
from odoo.exceptions import UserError


class WkStudentReactivateWizard(models.TransientModel):
    """Reactivar estudiante aplazado (ajustes nov-2026).

    Es la reversa de Aplazar: pide un motivo obligatorio, pasa al estudiante
    a Liberado y genera una nueva actividad para que Contabilidad haga la
    reclasificación inversa. No lo vuelve a inscribir en ninguna clase.
    """

    _name = 'wk.school.colombo.student.reactivate.wizard'
    _description = 'Reactivar estudiante'

    student_id = fields.Many2one('student.student', required=True)
    reason = fields.Text(string="Motivo", required=True)
    # Consulta de la inscripción de origen (curso, período, facturas y valores
    # pagados). Solo lectura: reactivar no cancela, modifica ni emite
    # documentos contables.
    enrollment_ids = fields.Many2many(
        'student.enrollment', string="Inscripciones del estudiante",
        compute='_compute_enrollment_ids')

    @api.depends('student_id')
    def _compute_enrollment_ids(self):
        for wizard in self:
            wizard.enrollment_ids = self.env['student.enrollment'].search(
                [('student_id', '=', wizard.student_id.id)],
                order='enrollment_date desc, id desc')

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
                "Solo un usuario autorizado (Officer o Admin) puede reactivar "
                "a un estudiante."))
        student = self.student_id
        if student.academic_status != 'postponed':
            raise UserError(_(
                "Solo se puede reactivar a un estudiante en estado Aplazado."))
        student._wk_log_academic_status_change(
            'released', change_type='manual', reason=self.reason)
        student.academic_status = 'released'
        student.message_post(body=_(
            "Estudiante reactivado (pasa a Liberado). Motivo: %(reason)s",
            reason=self.reason))
        student._wk_schedule_accounting_activity(self.reason, kind='reactivate')
        return {'type': 'ir.actions.act_window_close'}
