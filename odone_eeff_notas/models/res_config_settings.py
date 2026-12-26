# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    odone_fs_ai_provider = fields.Selection([
        ('anthropic', "Claude (Anthropic)"),
        ('openai', "OpenAI"),
        ('google', "Gemini (Google)"),
        ('odoo', "App de IA de Odoo"),
    ], string="Proveedor de IA para notas", default='anthropic',
        config_parameter='odone_eeff_notas.ai_provider',
        help="'App de IA de Odoo' usa los proveedores y llaves configurados en la app de IA (enterprise).")
    odone_fs_ai_api_key = fields.Char(string="API key de IA para notas", config_parameter='odone_eeff_notas.ai_api_key')
    odone_fs_ai_model = fields.Char(string="Modelo", config_parameter='odone_eeff_notas.ai_model',
                                    help="Vacío usa el modelo por defecto del proveedor.")
    odone_fs_ai_max_tokens = fields.Integer(string="Máximo de tokens por nota", default=1500,
                                            config_parameter='odone_eeff_notas.ai_max_tokens')
    odone_fs_ai_model_placeholder = fields.Char(compute='_compute_odone_fs_ai_model_placeholder')

    @api.depends('odone_fs_ai_provider')
    def _compute_odone_fs_ai_model_placeholder(self):
        from .fs_ai import DEFAULT_MODELS  # noqa: PLC0415
        for settings in self:
            settings.odone_fs_ai_model_placeholder = DEFAULT_MODELS.get(settings.odone_fs_ai_provider) or ''
