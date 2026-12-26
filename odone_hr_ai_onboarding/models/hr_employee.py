# -*- coding: utf-8 -*-
from odoo import _, fields, models


class HrEmployee(models.Model):
    _inherit = 'hr.employee'

    ai_onboarding_ids = fields.One2many('hr.ai.onboarding', 'employee_id', 'Expedientes de vinculación',
                                        groups='hr.group_hr_user')

    def action_ai_onboarding(self):
        """Alternate entry: employee created without the agent or hired directly, same dossier and review."""
        self.ensure_one()
        dossier = self.ai_onboarding_ids.filtered(lambda record: record.state != 'applied')[:1]
        if not dossier:
            dossier = self.env['hr.ai.onboarding'].create({'employee_id': self.id, 'company_id': self.company_id.id})
            attachments = self.env['ir.attachment'].search([('res_model', '=', 'hr.employee'), ('res_id', '=', self.id)])
            dossier._add_documents_from(attachments)
        return dossier._get_records_action(name=_('Completar con IA'))
