from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    bi_ai_enabled = fields.Boolean(string='Activar asistente de tableros', config_parameter='odone_bi_dashboard_ai.enabled')
    bi_ai_model = fields.Selection(selection='_bi_ai_models', string='Modelo OpenAI',
                                   default='gpt-4.1-mini', config_parameter='odone_bi_dashboard_ai.model')
    bi_ai_instructions = fields.Text(string='Contexto adicional del negocio')
    bi_ai_default_model_id = fields.Many2one('bi.ai.model', string='Modelo inicial para nuevas conversaciones',
        config_parameter='odone_bi_dashboard_ai.default_model_id', domain="[('enabled', '=', True), ('provider_id.enabled', '=', True)]")

    @api.model
    def get_values(self):
        return {**super().get_values(), 'bi_ai_instructions': self.env['ir.config_parameter'].sudo().get_param(
            'odone_bi_dashboard_ai.instructions', '')}

    def set_values(self):
        super().set_values()
        self.env['ir.config_parameter'].sudo().set_param('odone_bi_dashboard_ai.instructions', self.bi_ai_instructions or '')

    @api.model
    def _bi_ai_models(self):
        from odoo.addons.ai.utils.llm_providers import PROVIDERS, DEPRECATED_MODELS
        return [model for provider in PROVIDERS if provider.name == 'openai'
                for model in provider.llms if model[0] not in DEPRECATED_MODELS
                and model[0].startswith(('gpt-4.1', 'gpt-4o', 'gpt-5', 'gpt-6'))]

    @api.constrains('bi_ai_enabled', 'bi_ai_model')
    def _check_bi_ai_model(self):
        if any(rec.bi_ai_enabled and not rec.bi_ai_model for rec in self):
            raise ValidationError(_('Seleccione un modelo para el asistente de tableros.'))
