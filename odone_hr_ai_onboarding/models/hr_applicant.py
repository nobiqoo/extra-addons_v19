# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class HrApplicant(models.Model):
    _inherit = 'hr.applicant'

    ai_onboarding_ids = fields.One2many('hr.ai.onboarding', 'applicant_id', 'Expedientes de vinculación')
    ai_onboarding_id = fields.Many2one('hr.ai.onboarding', 'Expediente de vinculación',
                                       compute='_compute_ai_onboarding_id')
    ai_onboarding_state = fields.Selection(
        lambda self: self.env['hr.ai.onboarding']._fields['state'].selection, string='Estado del expediente',
        compute='_compute_ai_onboarding_id')
    ai_onboarding_available = fields.Boolean(compute='_compute_ai_onboarding_available')
    applicant_id_type_id = fields.Many2one(related='partner_id.l10n_latam_identification_type_id',
                                           string='Tipo de identificación')
    applicant_vat = fields.Char(related='partner_id.vat', string='Número de identificación')
    applicant_street = fields.Char(related='partner_id.street', string='Dirección')
    applicant_city_id = fields.Many2one(related='partner_id.city_id', string='Ciudad')

    @api.depends('ai_onboarding_ids.state')
    def _compute_ai_onboarding_id(self):
        for applicant in self:
            applicant.ai_onboarding_id = applicant.ai_onboarding_ids[:1]
            applicant.ai_onboarding_state = applicant.ai_onboarding_id.state

    @api.depends('stage_id', 'company_id.hr_ai_onboarding_stage_id', 'employee_id')
    def _compute_ai_onboarding_available(self):
        for applicant in self:
            company = applicant.company_id or self.env.company
            stage = company.hr_ai_onboarding_stage_id
            applicant.ai_onboarding_available = not applicant.employee_id and (
                not stage or (applicant.stage_id and applicant.stage_id.sequence >= stage.sequence))

    def action_ai_onboarding(self):
        """HU-01: opens the dossier of the applicant, with the CV already attached."""
        self.ensure_one()
        if not self.ai_onboarding_available:
            raise UserError(_('Completar con IA se habilita desde la etapa %s.',
                              (self.company_id or self.env.company).hr_ai_onboarding_stage_id.name))
        dossier = self.ai_onboarding_ids.filtered(lambda record: record.state != 'applied')[:1]
        if not dossier:
            dossier = self.env['hr.ai.onboarding'].create({
                'applicant_id': self.id,
                'company_id': (self.company_id or self.env.company).id,
            })
            dossier._add_documents_from(self.attachment_ids)
        return dossier._get_records_action(name=_('Completar con IA'))

    def action_open_ai_onboarding(self):
        self.ensure_one()
        return self.ai_onboarding_id._get_records_action(name=_('Expediente de vinculación'))

    def _ai_onboarding_applicant_vals(self, values):
        """Hook: values of the applicant's own fields written when the dossier is approved.
        ``values`` maps each accepted key (see FIELDS of hr.ai.onboarding) to its line; ``line.value`` is the
        text and ``line._record()`` the record it points to (city, country...).

        Also fills the residence fields that some databases add to the applicant (module hr_recruitment_data),
        only when they exist."""
        vals = {}
        if values.get('street') and 'address_recruitment' in self._fields:
            vals['address_recruitment'] = values['street'].value
        city = values.get('city') and 'city_recruitment_id' in self._fields and values['city']._record()
        if city:
            vals['city_recruitment_id'] = city.id
        if values.get('birthdate') and 'birthdate_recruitment' in self._fields:
            vals['birthdate_recruitment'] = fields.Date.to_date(values['birthdate'].value)
        return vals

    def create_employee_from_applicant(self):
        """HU-04: with an approved dossier, Crear empleado leaves the employee filled in the same transaction."""
        dossier = self.ai_onboarding_ids.filtered(lambda record: record.state == 'approved')[:1]
        if dossier:
            # Names of the ID on the contact before the employee takes its name from it
            dossier._apply_partner(dossier._accepted()[0])
        action = super().create_employee_from_applicant()
        if dossier and action.get('res_id'):
            dossier._apply_employee(self.env['hr.employee'].browse(action['res_id']))
        return action
