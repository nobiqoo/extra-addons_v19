# -*- coding: utf-8 -*-
import json
import logging
import re
import time

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.ai.utils.llm_api_service import LLMApiService
from odoo.addons.ai.utils.llm_providers import TEMPERATURE_MAP

_logger = logging.getLogger(__name__)

GEMINI_MAX_FILE_MB = 18  # Gemini admite hasta 20 MB por petición con los archivos en línea


class UsageLLMApiService(LLMApiService):
    """Suma los tokens de OpenAI y Gemini en `ai_usage_collector`, como ya lo hace ai_anthropic."""

    def _collect(self, usage):
        collector = self.env.context.get('ai_usage_collector')
        if collector is not None and usage:
            for key in ('input_tokens', 'cached_tokens', 'output_tokens'):
                collector[key] = collector.get(key, 0) + (usage.get(key) or 0)

    def _request_llm_openai_helper(self, *args, **kwargs):
        result = super()._request_llm_openai_helper(*args, **kwargs)
        self._collect(result[3])
        return result

    def _request_llm_google_helper(self, *args, **kwargs):
        result = super()._request_llm_google_helper(*args, **kwargs)
        self._collect(result[3])
        return result


def schema_for_provider(schema, provider):
    """Gemini describe los valores opcionales con anyOf; OpenAI y Claude aceptan type: [X, "null"]."""
    if provider != 'google':
        return schema
    if isinstance(schema, list):
        return [schema_for_provider(item, provider) for item in schema]
    if not isinstance(schema, dict):
        return schema
    result = {key: schema_for_provider(value, provider) for key, value in schema.items()}
    if isinstance(result.get('type'), list):
        types = result.pop('type')
        result['anyOf'] = [{'type': t} for t in types]
    return result


class MagMediaAiConfig(models.Model):
    _name = 'mag.media.ai.config'
    _description = 'Configuración del asistente de medios magnéticos'
    _rec_name = 'company_id'

    _company_uniq = models.Constraint(
        'UNIQUE(company_id)',
        'Solo puede haber una configuración del asistente por compañía.',
    )

    company_id = fields.Many2one('res.company', 'Compañía', required=True, ondelete='cascade',
                                 default=lambda self: self.env.company)
    enabled = fields.Boolean('Activo', default=True)
    agent_id = fields.Many2one(
        'ai.agent', 'Agente', required=True,
        default=lambda self: self.env.ref('l10n_co_magnetic_media.ai_agent_mag_media', raise_if_not_found=False),
        help='El modelo del agente define el proveedor (Claude, OpenAI o Gemini) y su estilo de respuesta.')
    llm_model = fields.Selection(related='agent_id.llm_model', readonly=False)
    response_style = fields.Selection(related='agent_id.response_style', readonly=False)
    knowledge_base = fields.Html(
        'Criterios de la compañía',
        help='Criterios contables y tributarios propios (p. ej. cómo clasifica ciertos gastos). '
             'Se le entregan al asistente en cada consulta y propuesta. La norma y la configuración prevalecen.')
    allow_partner_data = fields.Boolean(
        'Permitir consultas por tercero en el chat',
        help='Apagado (recomendado): al proveedor de IA solo se envían la resolución, el plan de cuentas con '
             'sus totales y resúmenes sin datos de terceros. Encendido: la herramienta de consulta por tercero '
             'envía los valores de un tercero cuando el usuario lo pide por su identificación.')
    accounts_batch_size = fields.Integer('Cuentas por llamada', default=60,
                                         help='Cuántas cuentas se envían en cada llamada de la relación de cuentas.')
    max_file_mb = fields.Float('Tamaño máximo por archivo (MB)', default=25.0)
    watch_enabled = fields.Boolean(
        'Vigilar resoluciones nuevas',
        help='Una tarea mensual revisa la página indicada y crea en borrador las resoluciones de exógena que '
             'no estén registradas, con una actividad para el responsable.')
    watch_url = fields.Char(
        'Página a revisar',
        help='Página con el listado de resoluciones (HTML con texto, no una página que cargue el contenido '
             'con JavaScript). Se buscan menciones de "Resolución N de AAAA" cerca de "exógena".')
    watch_user_id = fields.Many2one('res.users', 'Responsable de la norma', domain=[('share', '=', False)])
    last_watch = fields.Datetime('Última revisión', readonly=True)
    last_watch_result = fields.Char('Resultado de la última revisión', readonly=True)

    @api.constrains('accounts_batch_size')
    def _check_batch(self):
        for config in self:
            if not 5 <= config.accounts_batch_size <= 300:
                raise ValidationError(_('Las cuentas por llamada deben estar entre 5 y 300.'))

    @api.model
    def _get(self, company=None, raise_if_missing=True):
        company = company or self.env.company
        config = self.sudo().search([('company_id', '=', company.id)], limit=1)
        if not config and raise_if_missing:
            agent = self.env.ref('l10n_co_magnetic_media.ai_agent_mag_media', raise_if_not_found=False)
            if not agent:
                raise UserError(_('Configure el asistente de medios magnéticos para la compañía %s.') % company.name)
            config = self.sudo().create({'company_id': company.id, 'agent_id': agent.id})
        if config and raise_if_missing and not config.enabled:
            raise UserError(_('El asistente de medios magnéticos está apagado para la compañía %s.') % company.name)
        return config

    def _context_text(self, format_code=None, account_code=None, kinds=None):
        """Criterios de la compañía y lecciones aprendidas, para el prompt."""
        self.ensure_one()
        parts = []
        if self.knowledge_base and re.sub(r'<[^>]+>', '', self.knowledge_base).strip():
            parts.append('## Criterios de la compañía\n' + re.sub(r'<[^>]+>', ' ', self.knowledge_base).strip())
        lessons = self.env['mag.media.lesson'].sudo().with_company(self.company_id)._applicable(
            format_code=format_code, account_code=account_code, kinds=kinds)
        if lessons:
            parts.append('## Lecciones aprendidas (aprobadas por el contador; síguelas)\n' + '\n'.join(
                '- [%s] %s%s' % (l.id, l.content, (' (formato %s)' % l.format_code) if l.format_code else '')
                for l in lessons))
        return '\n\n'.join(parts), lessons

    # ── Llamada al proveedor ────────────────────────────────────────────────

    def _max_file_mb(self):
        self.ensure_one()
        limit = self.max_file_mb or 25.0
        if self.agent_id and self.agent_id.sudo()._get_provider() == 'google':
            limit = min(limit, GEMINI_MAX_FILE_MB)
        return limit

    def _call_llm(self, kind, system_prompt, user_prompt, schema=None, files=None, ref=None, extra=''):
        """Llama al proveedor del agente y devuelve (respuesta_dict_o_texto, ejecución).

        No usa herramientas: es una extracción con salida JSON. Cada llamada queda registrada
        con su duración, tokens y resultado.
        """
        self.ensure_one()
        agent = self.agent_id.sudo()
        if not agent:
            raise UserError(_('Defina el agente del asistente de medios magnéticos.'))
        collector = {}
        env = self.env(context=dict(self.env.context, ai_usage_collector=collector))
        run = self.env['mag.media.ai.run'].sudo().create({
            'company_id': self.company_id.id, 'kind': kind,
            'llm_model': '%s (%s)' % (agent.llm_model, agent._get_provider()),
            'reference': ref or '', 'prompt': user_prompt[:20000], 'state': 'running',
        })
        start = time.time()
        try:
            provider = agent._get_provider()
            service = UsageLLMApiService(env=env, provider=provider)
            responses = service.request_llm(
                agent.llm_model,
                [system_prompt] + ([extra] if extra else []),
                [user_prompt],
                files=files or None,
                schema=schema_for_provider(schema, provider) if schema else None,
                temperature=TEMPERATURE_MAP.get(agent.response_style, 0.2),
            )
            text = '\n'.join(r for r in responses if r)
            result = self._parse_json(text) if schema else text
        except Exception as e:
            run.write({'state': 'error', 'error': str(e)[:2000], 'duration': time.time() - start,
                       **self._usage_vals(collector)})
            # La ejecución con el error queda registrada aunque la transacción de la acción se revierta
            self._commit_run_error(run)
            if isinstance(e, UserError):
                raise
            raise UserError(_('El asistente no pudo responder: %s') % e) from e
        run.write({'state': 'done', 'response': text[:100000], 'duration': time.time() - start,
                   **self._usage_vals(collector)})
        return result, run

    def _commit_run_error(self, run):
        """Guarda el error en una transacción aparte (la de la acción puede revertirse)."""
        vals = run.read(['company_id', 'kind', 'llm_model', 'reference', 'prompt', 'error', 'duration',
                         'input_tokens', 'output_tokens', 'cached_tokens'])[0]
        vals['company_id'] = vals['company_id'] and vals['company_id'][0]
        vals.pop('id', None)
        vals['state'] = 'error'
        if self.env.context.get('mag_media_ai_no_commit') or getattr(self.env.registry, 'in_test_mode', lambda: False)():
            return
        try:
            with self.env.registry.cursor() as cr:
                self.env(cr=cr)['mag.media.ai.run'].sudo().create(vals)
        except Exception:  # noqa: BLE001
            _logger.exception('No se pudo registrar el error del asistente')

    @staticmethod
    def _usage_vals(collector):
        return {
            'input_tokens': collector.get('input_tokens', 0),
            'output_tokens': collector.get('output_tokens', 0),
            'cached_tokens': collector.get('cached_tokens', 0),
        }

    @staticmethod
    def _parse_json(text):
        text = (text or '').strip()
        try:
            return json.loads(text)
        except ValueError:
            pass
        fenced = re.search(r'```(?:json)?\s*(\{.*\})\s*```', text, re.S)
        if fenced:
            return json.loads(fenced.group(1))
        start, end = text.find('{'), text.rfind('}')
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise UserError(_('La respuesta del asistente no es JSON válido.'))

    # ── Vigilancia de la norma ──────────────────────────────────────────────

    RESOLUTION_RE = re.compile(r'(?i)resoluci[oó]n\s*(?:no\.?|n[uú]mero)?\s*(\d{3,6})\s*(?:del?|de\s+fecha)?\s*'
                               r'(?:\d{1,2}\s+de\s+\w+\s+de\s+)?(20\d{2})')

    @api.model
    def _cron_watch_norm(self):
        for config in self.sudo().search([('watch_enabled', '=', True), ('watch_url', '!=', False)]):
            try:
                config._watch_norm()
            except Exception as e:  # noqa: BLE001 - una compañía no debe detener a las demás
                _logger.warning('Vigilancia de la norma de exógena (%s): %s', config.company_id.name, e)
                config.write({'last_watch': fields.Datetime.now(), 'last_watch_result': str(e)[:250]})

    def action_watch_now(self):
        self.ensure_one()
        found = self._watch_norm()
        return {'type': 'ir.actions.client', 'tag': 'display_notification', 'params': {
            'title': _('Vigilancia de la norma'), 'message': self.last_watch_result,
            'type': 'success' if found else 'info', 'sticky': False}}

    def _watch_norm(self):
        """Busca en la página resoluciones que mencionen exógena y crea las que no estén registradas."""
        import html as html_lib
        import requests
        self.ensure_one()
        response = requests.get(self.watch_url, timeout=40, headers={'User-Agent': 'Odoo exogena assistant'})
        response.raise_for_status()
        text = re.sub(r'(?is)<(script|style)[^>]*>.*?</\1>', ' ', response.text)
        text = re.sub(r'\s+', ' ', html_lib.unescape(re.sub(r'<[^>]+>', ' ', text)))
        if len(text) < 200:
            self.write({'last_watch': fields.Datetime.now(),
                        'last_watch_result': _('La página no tiene texto legible (¿carga con JavaScript?).')})
            return self.env['mag.media.resolution']
        Resolution = self.env['mag.media.resolution'].sudo()
        created = Resolution
        for match in self.RESOLUTION_RE.finditer(text):
            window = text[max(0, match.start() - 300):match.end() + 300]
            if not re.search(r'(?i)ex[oó]gena|medios magn[eé]ticos', window):
                continue
            number, year = match.group(1).zfill(6), int(match.group(2))
            if Resolution.search_count(['|', ('number', 'in', [number, number.lstrip('0')]),
                                        ('name', 'ilike', number.lstrip('0'))]):
                continue
            resolution = Resolution.create({
                'name': _('Resolución %(n)s de %(y)s', n=number, y=year), 'number': number,
                'year_from': year, 'url': self.watch_url, 'state': 'draft',
                'text': window,
            })
            resolution.message_post(body=_('Detectada automáticamente en %s. Confirme el número, la fecha, el año '
                                           'gravable desde el que rige y adjunte el PDF antes de analizarla.')
                                    % self.watch_url)
            user = self.watch_user_id or self.env.ref('base.user_admin', raise_if_not_found=False)
            if user:
                resolution.activity_schedule('mail.mail_activity_data_todo', user_id=user.id,
                                             summary=_('Revisar resolución de exógena %s') % number)
            created |= resolution
        self.write({'last_watch': fields.Datetime.now(),
                    'last_watch_result': _('%s resoluciones nuevas') % len(created) if created
                    else _('Sin resoluciones nuevas')})
        return created

    @api.model
    def _action_open_chat(self):
        config = self._get()
        return config.agent_id.open_agent_chat()


class MagneticMedia(models.Model):
    _inherit = 'mag.media'

    def action_open_ai_assistant(self):
        return self.env['mag.media.ai.config']._action_open_chat()
