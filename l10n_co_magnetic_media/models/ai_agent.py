# -*- coding: utf-8 -*-
from odoo import fields, models
from odoo.tools import html2plaintext


class AiAgent(models.Model):
    _inherit = 'ai.agent'

    mag_media_assistant = fields.Boolean(
        'Asistente de medios magnéticos',
        help='Agrega al contexto del agente los criterios de la compañía y las lecciones aprendidas de exógena.')

    def _generate_response(self, prompt, chat_history=None, extra_system_context=""):
        if self.mag_media_assistant and chat_history:
            # El chat de Odoo envía primero un contexto vacío a los agentes que no son "Ask AI", y los
            # mensajes con solo adjuntos no tienen texto: Gemini y Claude rechazan partes vacías.
            chat_history = [message for message in chat_history
                            if not isinstance(message.get('content'), str)
                            or html2plaintext(message['content'] or '').strip()]
        return super()._generate_response(prompt, chat_history=chat_history,
                                          extra_system_context=extra_system_context)

    def _build_system_context(self, extra_system_context=""):
        messages = super()._build_system_context(extra_system_context=extra_system_context)
        if self.mag_media_assistant:
            # El core agrega el contexto extra aunque esté vacío: sin partes vacías para ningún proveedor
            messages = [m for m in messages if not isinstance(m, str) or m.strip()]
            config = self.env['mag.media.ai.config']._get(raise_if_missing=False)
            if config:
                text, lessons = config._context_text()
                if text:
                    messages.append(text)
                    lessons._mark_used()
        return messages
