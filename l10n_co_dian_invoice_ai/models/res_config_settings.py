# -*- coding: utf-8 -*-
from odoo import _, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    def action_open_dian_ai_config(self):
        """Configuration of the agent of the current company, created if it does not exist."""
        Config = self.env['dian.ai.config']
        config = Config.search([('company_id', '=', self.env.company.id)], limit=1)
        return {
            'type': 'ir.actions.act_window',
            'name': _('Agente de causación DIAN'),
            'res_model': 'dian.ai.config',
            'view_mode': 'form',
            'res_id': config.id,
            'context': {'default_company_id': self.env.company.id},
            'target': 'current',
        }
