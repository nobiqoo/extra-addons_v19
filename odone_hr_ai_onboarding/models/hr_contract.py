# -*- coding: utf-8 -*-
from odoo import api, models


class HrContract(models.Model):
    _inherit = 'hr.contract'

    @api.model_create_multi
    def create(self, vals_list):
        """The contract of an employee filled by the agent takes the EPS, pension and severance funds of
        the certificates and the job title, when the user did not set them."""
        dossiers = {}
        for vals in vals_list:
            dossier = vals.get('employee_id') and self.env['hr.ai.onboarding'].search([
                ('employee_id', '=', vals['employee_id']), ('state', '=', 'applied')], limit=1)
            if dossier:
                for field_name, value in dossier._contract_vals().items():
                    if not vals.get(field_name):
                        vals[field_name] = value
                dossiers[id(vals)] = dossier
        contracts = super().create(vals_list)
        for contract, vals in zip(contracts, vals_list):
            dossier = dossiers.get(id(vals))
            if dossier:
                dossier.contract_id = contract
                contract.message_post(body=dossier._signature())
        return contracts
