# -*- coding: utf-8 -*-
from odoo import _, fields, models
from odoo.exceptions import UserError

from ..models.hr_provision_ai_lesson import LESSON_KINDS


class HrProvisionApproveWizard(models.TransientModel):
    _name = 'hr.provision.approve.wizard'
    _description = 'Confirmar aprobación con advertencias'

    review_id = fields.Many2one('hr.provision.review', required=True)
    warning_count = fields.Integer(string='Advertencias abiertas', readonly=True)

    def action_confirm(self):
        return self.review_id.with_context(provision_confirm_warnings=True).action_approve()


class HrProvisionReopenWizard(models.TransientModel):
    _name = 'hr.provision.reopen.wizard'
    _description = 'Reabrir revisión de provisiones'

    review_id = fields.Many2one('hr.provision.review', required=True)
    reason = fields.Text(string='Motivo', required=True)

    def action_confirm(self):
        self.review_id._reopen(self.reason)
        return {'type': 'ir.actions.act_window_close'}


class HrProvisionIssueResolveWizard(models.TransientModel):
    _name = 'hr.provision.issue.resolve.wizard'
    _description = 'Resolver inconsistencias'

    issue_ids = fields.Many2many('hr.provision.review.issue', string='Inconsistencias', required=True)
    state = fields.Selection([('justified', 'Justificada'), ('corrected', 'Corregida')], string='Resultado',
                             required=True, default='justified')
    justification = fields.Text(string='Justificación')

    def action_confirm(self):
        if self.state == 'justified' and not (self.justification or '').strip():
            raise UserError(_("La justificación es obligatoria."))
        self.issue_ids._resolve(self.state, self.justification)
        return {'type': 'ir.actions.act_window_close'}


class HrProvisionLessonWizard(models.TransientModel):
    _name = 'hr.provision.lesson.wizard'
    _description = 'Reportar a la IA'

    kind = fields.Selection(LESSON_KINDS, string='Tipo', required=True)
    line_id = fields.Many2one('hr.provision.review.line', string='Línea')
    issue_id = fields.Many2one('hr.provision.review.issue', string='Hallazgo')
    message_id = fields.Many2one('hr.provision.ai.message', string='Respuesta de la IA')
    report = fields.Text(
        string='¿Qué pasó?', required=True,
        help='Describa en sus palabras qué estaba mal y cómo debió detectarse o explicarse.')
    draft_with_ai = fields.Boolean(
        string='Que la IA la redacte en forma general', default=True,
        help='La IA reescribe el reporte como una lección general, sin datos del empleado. Si no, se guarda tal cual.')

    def _action_open(self, kind, line=None, issue=None, message=None):
        titles = dict(LESSON_KINDS)
        return {
            'type': 'ir.actions.act_window',
            'name': {'missed': _('La IA no lo detectó'), 'false_positive': _('Falso positivo'),
                     'wrong_explanation': _('Corregir explicación')}.get(kind, titles.get(kind)),
            'res_model': self._name,
            'view_mode': 'form',
            'target': 'new',
            'context': {
                'default_kind': kind,
                'default_line_id': line.id if line else False,
                'default_issue_id': issue.id if issue else False,
                'default_message_id': message.id if message else False,
            },
        }

    def action_confirm(self):
        self.ensure_one()
        line = self.line_id or self.issue_id.line_id or self.message_id.thread_id.line_id
        review = line.review_id or self.issue_id.review_id or self.message_id.thread_id.review_id
        report = self.report
        if self.message_id:
            report = _('%(report)s\n\nRespuesta de la IA que se corrige:\n%(answer)s', report=report,
                       answer=self.message_id.content or '')
        lesson = self.env['hr.provision.ai.lesson'].create({
            'name': _('Lección en redacción') if self.draft_with_ai else (self.report or '')[:80],
            'description': False if self.draft_with_ai else self.report,
            'user_report': report,
            'kind': self.kind,
            'company_id': review.company_id.id or self.env.company.id,
            'concept_ids': [(6, 0, line.concept_id.ids)] if line else False,
            'contract_type_ids': [(6, 0, line.contract_type_id.ids)] if line else False,
            'example_line_id': line.id or False,
            'example_issue_id': self.issue_id.id or False,
            'drafting': self.draft_with_ai,
        })
        if self.kind == 'false_positive' and self.issue_id:
            self.issue_id.write({'false_positive': True})
            if self.issue_id.lesson_id:
                self.issue_id.lesson_id.sudo().false_positives += 1
            if self.issue_id.state == 'open':
                self.issue_id._resolve('justified', _('Falso positivo: %s', self.report))
        if self.draft_with_ai:
            self.env['hr.provision.ai.request']._enqueue('lesson_draft', review, line=line, lesson=lesson)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'hr.provision.ai.lesson',
            'res_id': lesson.id,
            'view_mode': 'form',
            'target': 'current',
        }
