# -*- coding: utf-8 -*-
import os

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .dian_document import _same_vat

# Where each provider of the AI app takes its API key: (system parameter, environment variable)
PROVIDER_KEYS = {
    'openai': ('ai.openai_key', 'ODOO_AI_CHATGPT_TOKEN'),
    'google': ('ai.google_key', 'ODOO_AI_GEMINI_TOKEN'),
    'anthropic': ('ai.anthropic_key', 'ODOO_AI_ANTHROPIC_TOKEN'),
}
PROVIDER_NAMES = {'openai': 'OpenAI (ChatGPT)', 'google': 'Google (Gemini)', 'anthropic': 'Anthropic (Claude)'}


class DianAiConfig(models.Model):
    _name = 'dian.ai.config'
    _description = 'Configuración del agente de causación DIAN'
    _rec_name = 'company_id'
    _check_company_auto = True

    _company_uniq = models.Constraint(
        'UNIQUE(company_id)',
        'Solo puede haber una configuración del agente por compañía.',
    )

    company_id = fields.Many2one(
        'res.company', 'Compañía', required=True, ondelete='cascade',
        default=lambda self: self.env.company)
    enabled = fields.Boolean(
        'Activo', help='Mientras esté apagado, el agente no procesa documentos de esta compañía.')
    start_date = fields.Date(
        'Procesar documentos desde', required=True, default=fields.Date.context_today,
        help='El agente no causa ni envía eventos de documentos recibidos antes de esta fecha.')
    agent_id = fields.Many2one(
        'ai.agent', 'Agente', required=True,
        default=lambda self: self.env.ref(
            'l10n_co_dian_invoice_ai.ai_agent_dian_invoice', raise_if_not_found=False))
    llm_model = fields.Selection(
        selection=lambda self: self.env['ai.agent']._get_llm_model_selection(),
        string='Modelo de IA', compute='_compute_llm_model', inverse='_inverse_llm_model',
        help='Modelo con el que trabaja el agente: Claude (Anthropic), GPT (OpenAI) o Gemini (Google).')
    ai_provider = fields.Char('Proveedor de IA', compute='_compute_ai_provider')
    ai_key_missing = fields.Boolean(compute='_compute_ai_provider')
    user_id = fields.Many2one(
        'res.users', 'Usuario responsable', required=True, domain=[('share', '=', False)],
        help='El agente y sus herramientas se ejecutan con los permisos de este usuario, '
             'que debe ser administrador de contabilidad y usuario de compras de la compañía.')
    review_user_id = fields.Many2one(
        'res.users', 'Revisor', domain=[('share', '=', False)],
        help='Recibe las actividades de revisión. Si está vacío, las recibe el usuario responsable.')
    mode = fields.Selection(
        [('draft', 'Borrador'), ('post', 'Causar')], 'Modo', required=True, default='draft',
        help='Borrador: la factura queda lista para que un usuario la publique. '
             'Causar: el agente la publica si pasan todas las validaciones.')
    confidence_threshold = fields.Float(
        'Umbral de confianza', default=0.9,
        help='Entre 0 y 1. Por debajo de este valor la factura queda en borrador.')
    line_tolerance_amount = fields.Float('Tolerancia por línea (valor)', default=1000.0)
    line_tolerance_percent = fields.Float('Tolerancia por línea (%)', default=0.1)
    total_tolerance_amount = fields.Float('Tolerancia del total (valor)', default=1000.0)
    total_tolerance_percent = fields.Float('Tolerancia del total (%)', default=0.1)
    journal_id = fields.Many2one(
        'account.journal', 'Diario de compras', check_company=True,
        domain=[('type', '=', 'purchase')],
        help='Si está vacío se usa el diario que asigne la orden de compra.')
    post_with_tax_adjustment = fields.Boolean(
        'Causar con impuesto ajustado',
        help='Si está activo, cuando el agente agrega o quita un impuesto causa la factura y '
             'la marca "Para revisión". Si no, la factura queda en borrador hasta la revisión.')
    auto_event_030 = fields.Boolean('Enviar acuse de recibo (030)', default=True)
    auto_event_032 = fields.Boolean('Enviar recibo del bien (032)', default=True)
    auto_event_033 = fields.Boolean(
        'Enviar aceptación expresa (033)',
        help='Si está apagado, se crea una actividad para que un usuario la apruebe.')
    purchase_order_policy = fields.Selection(
        [('required', 'Siempre requerida'),
         ('except_partners', 'Requerida, salvo excepciones'),
         ('not_required', 'No requerida')],
        'Orden de compra', required=True, default='required',
        help='Sin orden de compra, el agente crea la factura desde el XML. Nunca causa sin '
             'orden documentos con productos inventariables: esos deben recibirse primero.')
    no_purchase_partner_ids = fields.Many2many(
        'res.partner', 'dian_ai_config_no_purchase_partner_rel', 'config_id', 'partner_id',
        'Proveedores sin orden de compra',
        help='Documentos de estos proveedores se causan sin orden de compra.')
    no_purchase_service = fields.Boolean(
        'Servicios sin orden de compra',
        help='Los documentos cuyas líneas son todas productos de tipo servicio se causan sin orden de compra.')
    no_purchase_categ_ids = fields.Many2many(
        'product.category', 'dian_ai_config_no_purchase_categ_rel', 'config_id', 'categ_id',
        'Categorías sin orden de compra',
        help='Conceptos que no llevan orden de compra: productos de estas categorías (o de sus '
             'subcategorías).')
    no_purchase_product_ids = fields.Many2many(
        'product.product', 'dian_ai_config_no_purchase_product_rel', 'config_id', 'product_id',
        'Productos sin orden de compra', domain=[('purchase_ok', '=', True)],
        help='Conceptos que no llevan orden de compra: estos productos.')
    batch_size = fields.Integer('Documentos por ejecución', default=10)
    knowledge_base = fields.Html(
        'Base de conocimiento tributario',
        help='Matriz de retenciones, excepciones por proveedor y criterios internos de la '
             'compañía. La configuración de Odoo prevalece sobre este texto.')

    @api.depends('agent_id.llm_model')
    def _compute_llm_model(self):
        for config in self:
            config.llm_model = config.agent_id.sudo().llm_model

    def _inverse_llm_model(self):
        # Only accounting managers reach the configuration; the agent is managed by administrators
        for config in self.filtered(lambda config: config.agent_id and config.llm_model):
            config.agent_id.sudo().llm_model = config.llm_model

    @api.depends('llm_model')
    def _compute_ai_provider(self):
        parameters = self.env['ir.config_parameter'].sudo()
        for config in self:
            provider = config.agent_id and config.agent_id.sudo()._get_provider()
            config.ai_provider = PROVIDER_NAMES.get(provider, provider or False)
            key_parameter, key_variable = PROVIDER_KEYS.get(provider, (None, None))
            config.ai_key_missing = bool(key_parameter) and not (
                parameters.get_param(key_parameter) or os.getenv(key_variable))

    def _ai_purchase_required(self, sender_vat, products=None):
        """Whether a document of this sender with these products (one per XML line, empty
        when the line has none) needs a purchase order to be processed."""
        self.ensure_one()
        if self.purchase_order_policy == 'not_required':
            return False
        if self.purchase_order_policy == 'except_partners':
            if self._ai_no_purchase_partner(sender_vat):
                return False
            return not products or not all(self._ai_no_purchase_product(product) for product in products)
        return True

    def _ai_no_purchase_product(self, product):
        """Product that is an exception to the purchase order: a service, or a listed
        product or category. A storable product never is."""
        self.ensure_one()
        if not product or ('is_storable' in product._fields and product.is_storable):
            return False
        if self.no_purchase_service and product.type == 'service':
            return True
        if product in self.no_purchase_product_ids:
            return True
        return bool(self.no_purchase_categ_ids) and bool(
            product.filtered_domain([('categ_id', 'child_of', self.no_purchase_categ_ids.ids)]))

    def _ai_no_purchase_partner(self, sender_vat):
        self.ensure_one()
        return self.no_purchase_partner_ids.filtered(
            lambda partner: _same_vat(partner.vat, sender_vat)).commercial_partner_id[:1]

    @api.constrains('user_id', 'company_id')
    def _check_user_id(self):
        for config in self:
            if not config.user_id.has_group('account.group_account_manager') \
                    or not config.user_id.has_group('purchase.group_purchase_user'):
                raise ValidationError(_(
                    'El usuario responsable debe ser administrador de contabilidad y usuario de compras.'))
            if config.company_id not in config.user_id.company_ids:
                raise ValidationError(_(
                    'El usuario responsable debe tener acceso a la compañía %s.',
                    config.company_id.name))

    @api.constrains('confidence_threshold')
    def _check_confidence_threshold(self):
        for config in self:
            if not 0 <= config.confidence_threshold <= 1:
                raise ValidationError(_('El umbral de confianza debe estar entre 0 y 1.'))

    @api.constrains('batch_size')
    def _check_batch_size(self):
        for config in self:
            if config.batch_size < 1:
                raise ValidationError(_('Los documentos por ejecución deben ser al menos 1.'))
