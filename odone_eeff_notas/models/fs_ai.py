# -*- coding: utf-8 -*-
import logging
import re

import requests

from odoo import _, api, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext, html_sanitize

from .fs_tools import format_amount, format_percent

_logger = logging.getLogger(__name__)

PARAM_PREFIX = 'odone_eeff_notas.'
TIMEOUT = 120
DEFAULT_MODELS = {
    'anthropic': 'claude-sonnet-5-5',
    'openai': 'gpt-5-mini',
    'google': 'gemini-2.5-flash',
    'odoo': 'gpt-4.1',
}
SYSTEM_PROMPT = """Eres contador público en Colombia y redactas notas a los estados financieros bajo {marco}.
Reglas:
- Responde solo con HTML simple: <p>, <ul>, <li>, <strong>. Sin encabezados, sin tablas, sin bloques de código.
- No repitas la tabla de cifras de la nota: se presenta aparte. Menciona solo las cifras más relevantes.
- No inventes causas, hechos, contratos ni terceros. Si un dato hace falta para la revelación, escribe [COMPLETAR].
- Usa la política contable y el texto base como punto de partida; mantén un tono técnico, claro y breve.
- Escribe en español de Colombia, con separador de miles con punto."""


class OdoneFsAi(models.AbstractModel):
    _name = 'odone.fs.ai'
    _description = "Cliente de IA para notas de estados financieros"

    @api.model
    def _get_config(self):
        params = self.env['ir.config_parameter'].sudo()
        provider = params.get_param(PARAM_PREFIX + 'ai_provider') or 'anthropic'
        return {
            'provider': provider,
            'api_key': params.get_param(PARAM_PREFIX + 'ai_api_key') or '',
            'model': params.get_param(PARAM_PREFIX + 'ai_model') or DEFAULT_MODELS.get(provider),
            'max_tokens': int(params.get_param(PARAM_PREFIX + 'ai_max_tokens') or 1500),
        }

    @api.model
    def _generate(self, system_prompt, user_prompt):
        """Text of the answer and usage {'input': n, 'output': n}. Raise UserError with a clear message."""
        config = self._get_config()
        provider = config['provider']
        if provider == 'odoo':
            return self._generate_odoo(config, system_prompt, user_prompt)
        if not config['api_key']:
            raise UserError(_("Configure la API key de la IA en Ajustes › Contabilidad › Estados financieros con IA."))
        method = getattr(self, '_generate_%s' % provider, None)
        if not method:
            raise UserError(_("Proveedor de IA no soportado: %s", provider))
        try:
            return method(config, system_prompt, user_prompt)
        except requests.exceptions.Timeout as e:
            raise UserError(_("El proveedor de IA no respondió en %s segundos. Intente de nuevo.", TIMEOUT)) from e
        except requests.exceptions.RequestException as e:
            raise UserError(_("No se pudo conectar con el proveedor de IA: %s", e)) from e

    def _post(self, url, headers, payload):
        response = requests.post(url, headers=headers, json=payload, timeout=TIMEOUT)
        if response.status_code >= 400:
            try:
                error = response.json().get('error') or {}
                message = error.get('message') if isinstance(error, dict) else str(error)
            except ValueError:
                message = response.text[:300]
            raise UserError(_("El proveedor de IA devolvió un error (%(status)s): %(message)s",
                              status=response.status_code, message=message or response.reason))
        return response.json()

    def _generate_anthropic(self, config, system_prompt, user_prompt):
        data = self._post('https://api.anthropic.com/v1/messages', {
            'x-api-key': config['api_key'],
            'anthropic-version': '2023-06-01',
            'content-type': 'application/json',
        }, {
            'model': config['model'],
            'max_tokens': config['max_tokens'],
            'system': system_prompt,
            'messages': [{'role': 'user', 'content': user_prompt}],
        })
        text = ''.join(block.get('text', '') for block in data.get('content', []) if block.get('type') == 'text')
        usage = data.get('usage') or {}
        return text, {'input': usage.get('input_tokens', 0), 'output': usage.get('output_tokens', 0)}

    def _generate_openai(self, config, system_prompt, user_prompt):
        data = self._post('https://api.openai.com/v1/chat/completions', {
            'Authorization': 'Bearer %s' % config['api_key'],
            'Content-Type': 'application/json',
        }, {
            'model': config['model'],
            'max_completion_tokens': config['max_tokens'],
            'messages': [{'role': 'system', 'content': system_prompt}, {'role': 'user', 'content': user_prompt}],
        })
        choices = data.get('choices') or [{}]
        usage = data.get('usage') or {}
        return (choices[0].get('message') or {}).get('content') or '', {
            'input': usage.get('prompt_tokens', 0), 'output': usage.get('completion_tokens', 0)}

    def _generate_google(self, config, system_prompt, user_prompt):
        data = self._post(
            'https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent' % config['model'], {
                'x-goog-api-key': config['api_key'],
                'Content-Type': 'application/json',
            }, {
                'systemInstruction': {'parts': [{'text': system_prompt}]},
                'contents': [{'role': 'user', 'parts': [{'text': user_prompt}]}],
                'generationConfig': {'maxOutputTokens': config['max_tokens']},
            })
        candidates = data.get('candidates') or [{}]
        parts = (candidates[0].get('content') or {}).get('parts') or []
        usage = data.get('usageMetadata') or {}
        return ''.join(part.get('text', '') for part in parts), {
            'input': usage.get('promptTokenCount', 0), 'output': usage.get('candidatesTokenCount', 0)}

    def _generate_odoo(self, config, system_prompt, user_prompt):
        """Odoo AI app (enterprise): uses its providers and keys, including the ones added by other modules."""
        if 'ai.agent' not in self.env:
            raise UserError(_("La app de IA de Odoo no está instalada: elija otro proveedor en Ajustes."))
        from odoo.addons.ai.utils.llm_api_service import LLMApiService  # noqa: PLC0415
        from odoo.addons.ai.utils.llm_providers import get_provider  # noqa: PLC0415
        provider = get_provider(self.env, config['model'])
        try:
            responses = LLMApiService(self.env, provider).request_llm(
                config['model'], [system_prompt], [user_prompt], temperature=0.2)
        except UserError:
            raise
        except Exception as e:  # noqa: BLE001
            raise UserError(_("La app de IA de Odoo devolvió un error: %s", e)) from e
        return '\n'.join(responses or []), {}

    @api.model
    def _clean_html(self, text):
        """Remove code fences and sanitize; plain text is wrapped in paragraphs."""
        text = (text or '').strip()
        text = re.sub(r'^```[a-zA-Z]*\s*', '', text)
        text = re.sub(r'\s*```$', '', text).strip()
        if text and not re.search(r'<(p|ul|ol|li|strong|br)\b', text):
            text = ''.join('<p>%s</p>' % paragraph.strip() for paragraph in text.split('\n\n') if paragraph.strip())
        return html_sanitize(text)


class OdoneFsReportNote(models.Model):
    _inherit = 'odone.fs.report.note'

    def _ai_prompts(self):
        """System and user prompt. Only company name, NIT and city, titles and aggregated figures:
        never partners nor journal items."""
        self.ensure_one()
        report = self.report_id
        template = report.template_id
        company = report.company_id
        from .fs_report import FRAMEWORK_LABELS  # noqa: PLC0415
        labels = report.period_labels or []
        system_prompt = SYSTEM_PROMPT.format(marco=FRAMEWORK_LABELS.get(template.framework, ''))
        if template.ai_instructions:
            system_prompt += "\nInstrucciones de la compañía:\n%s" % template.ai_instructions

        scale_label = dict(template._fields['scale'].selection).get(template.scale)
        parts = [
            "Compañía: %s" % company.name,
            "NIT: %s" % (company.vat or ''),
            "Ciudad: %s" % (company.city or ''),
            "Fecha de corte: %s" % report.date_to.strftime('%d/%m/%Y'),
            "Cifras en: %s" % scale_label,
            "",
            "Nota %s. %s (%s)" % (self.display_number, self.title,
                                  dict(self._fields['note_type'].selection).get(self.note_type)),
        ]
        if self.note_type == 'figures':
            show_variation = len(labels) > 1
            header = ["Detalle"] + labels + (["Variación $", "Variación %"] if show_variation else [])
            rows = [" | ".join(header)]
            for detail in self.detail_ids:
                values = [format_amount(detail['display_%s' % (i + 1)]) for i in range(len(labels))]
                if show_variation:
                    values += [format_amount(detail.variation), format_percent(detail.variation_pct)]
                rows.append(" | ".join([detail.name] + values))
            totals = [format_amount(self['display_%s' % (i + 1)]) for i in range(len(labels))]
            if show_variation:
                totals += [format_amount(self.variation), format_percent(self.variation_pct)]
            rows.append(" | ".join(["Total"] + totals))
            parts += ["Tabla de la nota (no la repitas):", *rows]
        if self.referenced_in:
            parts.append("Rubros de los estados donde se referencia: %s" % self.referenced_in)
        if self.base_text:
            parts += ["", "Texto base:", html2plaintext(self.base_text)]
        if self.note_id.policy:
            parts += ["", "Política contable:", html2plaintext(self.note_id.policy)]
        if self.note_id.ai_instructions:
            parts += ["", "Instrucciones de esta nota:", self.note_id.ai_instructions]
        parts += ["", "Redacta la nota."]
        return system_prompt, "\n".join(parts)

    def _ai_write(self):
        """Write the notes with AI. Every answer is obtained before writing, so an error of the
        provider leaves all the notes unchanged."""
        notes = self.filtered(lambda n: n.visible and n.note_id.ai_enabled and not n.locked)
        if not notes:
            raise UserError(_("No hay notas para redactar: deben estar visibles, con IA activa y sin bloquear."))
        notes.report_id._check_not_approved()
        Ai = self.env['odone.fs.ai']
        config = Ai._get_config()
        answers, usage = [], {'input': 0, 'output': 0}
        for note in notes:
            text, note_usage = Ai._generate(*note._ai_prompts())
            text = Ai._clean_html(text)
            if not html2plaintext(text or '').strip():
                raise UserError(_("La IA devolvió una respuesta vacía para la nota %s.", note.display_number))
            answers.append((note, text))
            for key in usage:
                usage[key] += note_usage.get(key, 0)
        for note, text in answers:
            note.with_context(odone_fs_ai=True).write({
                'text': text, 'text_source': 'ai', 'ai_signature': note.signature, 'ai_outdated': False,
                'ai_model': config['model'],
            })
        tokens = _(", tokens de entrada %(input)s y de salida %(output)s", **usage) if any(usage.values()) else ''
        for report in notes.report_id:
            count = len(notes.filtered(lambda n, report=report: n.report_id == report))
            report.message_post(body=_(
                "Notas redactadas con IA: %(count)s (%(provider)s, modelo %(model)s%(tokens)s).",
                count=count, provider=config['provider'], model=config['model'], tokens=tokens))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': _("Se redactaron %s nota(s) con IA.", len(notes)),
                'next': {'type': 'ir.actions.client', 'tag': 'soft_reload'},
            },
        }
