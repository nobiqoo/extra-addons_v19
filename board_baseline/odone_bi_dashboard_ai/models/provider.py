"""Administrator-managed connections; the chat only receives a public model catalog."""
import os
import re
from urllib.parse import urlsplit

from odoo import api, fields, models, _
from odoo.exceptions import UserError, ValidationError


PRESETS = {
    'openai': ('OpenAI', 'responses', 'https://api.openai.com/v1', 'bearer'),
    'anthropic': ('Anthropic · Claude', 'anthropic', 'https://api.anthropic.com/v1', 'anthropic'),
    'google': ('Google · Gemini', 'gemini', 'https://generativelanguage.googleapis.com/v1beta', 'google'),
    'deepseek': ('DeepSeek', 'chat', 'https://api.deepseek.com', 'bearer'),
    'mistral': ('Mistral', 'chat', 'https://api.mistral.ai/v1', 'bearer'),
    'groq': ('Groq', 'chat', 'https://api.groq.com/openai/v1', 'bearer'),
    'xai': ('xAI · Grok', 'responses', 'https://api.x.ai/v1', 'bearer'),
    'openrouter': ('OpenRouter', 'chat', 'https://openrouter.ai/api/v1', 'bearer'),
    'ollama': ('Ollama · Local', 'chat', 'http://127.0.0.1:11434/v1', 'none'),
    'azure': ('Azure OpenAI', 'responses', '', 'api_key'),
    'compatible': ('Otra API compatible', 'chat', '', 'bearer'),
}
NATIVE_KEYS = {
    'openai': ('ai.openai_key', 'ODOO_AI_CHATGPT_TOKEN'),
    'google': ('ai.google_key', 'ODOO_AI_GEMINI_TOKEN'),
    'anthropic': ('ai.anthropic_key', 'ODOO_AI_ANTHROPIC_TOKEN'),
}


class BiAiProvider(models.Model):
    _name = 'bi.ai.provider'
    _description = 'Conexión IA para tableros'
    _order = 'sequence, name, id'

    name = fields.Char(string='Nombre', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    enabled = fields.Boolean(string='Disponible en el asistente', default=True)
    provider = fields.Selection([(key, value[0]) for key, value in PRESETS.items()], string='Proveedor', required=True, default='compatible')
    protocol = fields.Selection([('responses', 'Responses API'), ('chat', 'Chat Completions'),
                                 ('anthropic', 'Anthropic Messages'), ('gemini', 'Gemini nativo')], string='Protocolo', required=True, default='chat')
    base_url = fields.Char(string='URL base de la API', groups='base.group_system')
    api_key = fields.Char(string='Clave API', groups='base.group_system', copy=False)
    reuse_native_key = fields.Boolean(string='Usar la clave configurada en Odoo', default=True, groups='base.group_system')
    auth_type = fields.Selection([('bearer', 'Bearer'), ('api_key', 'Cabecera api-key'),
                                  ('anthropic', 'Anthropic x-api-key'), ('google', 'Google x-goog-api-key'),
                                  ('none', 'Sin clave (servidor local)')], default='bearer', required=True, groups='base.group_system')
    api_version = fields.Char(string='Versión API de Anthropic', default='2023-06-01', groups='base.group_system')
    timeout = fields.Integer(
        string='Espera del catálogo de modelos (segundos)', default=45, groups='base.group_system',
        help='Tiempo de espera al consultar los modelos disponibles de este proveedor.',
    )
    max_tokens = fields.Integer(string='Máximo de tokens por respuesta', default=6000, groups='base.group_system')
    model_ids = fields.One2many('bi.ai.model', 'provider_id', string='Modelos')
    configured = fields.Boolean(string='Conexión configurada', compute='_compute_configured')

    @api.depends('base_url', 'api_key', 'auth_type', 'reuse_native_key', 'provider')
    def _compute_configured(self):
        for provider in self:
            config = provider.sudo()
            provider.configured = bool(config.base_url and (config.auth_type == 'none' or config._api_token()))

    def _api_token(self):
        self.ensure_one()
        config = self.sudo()
        if config.api_key:
            return config.api_key.strip()
        if config.reuse_native_key and config.provider in NATIVE_KEYS:
            key, variable = NATIVE_KEYS[config.provider]
            return self.env['ir.config_parameter'].sudo().get_param(key) or os.getenv(variable) or ''
        return ''

    @api.onchange('provider')
    def _onchange_provider(self):
        if self.provider:
            name, protocol, url, auth = PRESETS[self.provider]
            self.update({'name': name, 'protocol': protocol, 'base_url': url, 'auth_type': auth})

    @api.constrains('base_url', 'api_key', 'api_version', 'timeout', 'max_tokens', 'provider')
    def _check_configuration(self):
        for provider in self:
            if not 5 <= provider.timeout <= 120 or not 1024 <= provider.max_tokens <= 24000:
                raise ValidationError(_('Use entre 5 y 120 segundos para el catálogo de modelos y entre 1.024 y 24.000 tokens por respuesta.'))
            if provider.base_url:
                try:
                    url = urlsplit(provider.base_url)
                    valid = (url.scheme in {'https', 'http'} and url.hostname and not url.username and not url.password
                             and not url.query and not url.fragment and not any(char.isspace() for char in provider.base_url))
                    if url.scheme == 'http' and provider.provider not in {'ollama', 'compatible'}:
                        valid = False
                    url.port
                except ValueError:
                    valid = False
                if not valid:
                    raise ValidationError(_('Escriba una URL base válida, sin credenciales, parámetros ni fragmentos. Use HTTPS para proveedores externos.'))
            if any('\n' in (value or '') or '\r' in (value or '') for value in (provider.api_key, provider.api_version)):
                raise ValidationError(_('La clave y la versión de la API no deben incluir saltos de línea.'))

    def action_fetch_models(self):
        self.ensure_one()
        self.check_access('write')
        if not self.env.user.has_group('base.group_system'):
            from odoo.exceptions import AccessError
            raise AccessError(_('Solo un administrador puede consultar el catálogo del proveedor.'))
        from .transport import DashboardTransport
        items = DashboardTransport(self.env, self.sudo(), model=None).list_models()
        existing = {model.code for model in self.with_context(active_test=False).model_ids}
        values = [{'provider_id': self.id, 'code': code, 'name': label, 'enabled': False}
                  for code, label in items if code not in existing]
        if values:
            self.env['bi.ai.model'].create(values)
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'type': 'success', 'sticky': False, 'message': _('%s modelos agregados. Active los que quiera ofrecer a los usuarios.', len(values)),
            'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
        }}


class BiAiModel(models.Model):
    _name = 'bi.ai.model'
    _description = 'Modelo IA disponible para tableros'
    _order = 'sequence, name, id'

    name = fields.Char(string='Nombre visible', required=True)
    code = fields.Char(string='Identificador del modelo / despliegue', required=True)
    provider_id = fields.Many2one('bi.ai.provider', string='Conexión', required=True, ondelete='cascade')
    active = fields.Boolean(default=True)
    enabled = fields.Boolean(string='Ofrecer al usuario', default=True)
    sequence = fields.Integer(default=10)
    supports_images = fields.Boolean(string='Admite imágenes', default=False)
    supports_pdf = fields.Boolean(string='Admite PDF', default=False)

    _unique_model = models.Constraint('UNIQUE(provider_id, code)', 'El modelo ya existe en esta conexión.')

    @api.ondelete(at_uninstall=False)
    def _unlink_except_in_use(self):
        if self.env['bi.ai.session'].sudo().search_count([('ai_model_id', 'in', self.ids)], limit=1):
            raise UserError(_('Este modelo está elegido en una conversación. Desactive «Ofrecer al usuario» para retirarlo sin cambiar la IA elegida por esa persona.'))

    @api.constrains('code', 'name', 'supports_pdf', 'provider_id')
    def _check_code(self):
        for model in self:
            if (not model.name.strip() or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/@+\-]{0,199}', model.code or '')
                    or any(part in {'.', '..'} for part in model.code.split('/'))):
                raise ValidationError(_('Escriba un nombre y un identificador de modelo válido, sin espacios.'))
            if model.supports_pdf and model.provider_id.protocol == 'chat':
                raise ValidationError(_('Para PDF nativo use Responses, Anthropic o Gemini. En Chat Completions puede habilitar imágenes y adjuntar capturas.'))

    def _public_metadata(self):
        self.ensure_one()
        provider = self.provider_id.sudo()
        return {'id': self.id, 'name': self.name, 'code': self.code, 'provider': provider.name,
                'configured': bool(provider.base_url and (provider.auth_type == 'none' or provider._api_token())),
                'images': self.supports_images, 'pdf': self.supports_pdf}
