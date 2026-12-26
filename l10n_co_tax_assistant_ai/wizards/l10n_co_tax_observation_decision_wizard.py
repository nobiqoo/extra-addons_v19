# -*- coding: utf-8 -*-
from odoo import fields, models


class L10nCoTaxObservationDecisionWizard(models.TransientModel):
    _name = 'l10n_co.tax.observation.decision.wizard'
    _description = 'Aceptar o descartar observaciones'

    observation_ids = fields.Many2many(
        'l10n_co.tax.return.observation', 'l10n_co_tax_obs_decision_rel', 'wizard_id', 'observation_id',
        string='Observaciones', required=True)
    decision = fields.Selection([('accepted', 'Aceptar'), ('discarded', 'Descartar')], 'Decisión', required=True)
    reason = fields.Text('Motivo', help='Obligatorio para descartar. Queda en la observación y en la regla aprendida.')

    def action_confirm(self):
        self.observation_ids._decide(self.decision, self.reason)
        return {'type': 'ir.actions.act_window_close'}
