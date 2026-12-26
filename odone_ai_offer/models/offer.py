import base64
import json
import logging
import re

import requests

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command

from ..lib import ai_client, content as content_lib, styles as styles_lib, voice as voice_lib

_logger = logging.getLogger(__name__)

MAX_INPUT_BYTES = 25 * 1024 * 1024

AGENT_SYSTEM_PROMPT = """Eres el agente de preventa de %(company)s, Gold Partner de Odoo en Colombia.
Trabajas con el comercial dentro de Odoo para construir propuestas comerciales (ofertas) muy bien diseñadas,
a la medida de cada cliente. El comercial te escribe o te dicta por voz. Puede:
 a) hacerte preguntas (sobre la oferta, el cliente, los insumos, precios, alcance) → respondes sin cambiar nada;
 b) pedirte construir o cambiar la oferta: contenido, alcance, incluye / no incluye, adicionales, fases, roadmap,
    precios, plan de pagos, soporte, orden de diapositivas o diseño.

Responde SIEMPRE con un único objeto JSON:
{"respuesta": "texto breve y claro en español para el comercial (si preguntó algo, aquí va la respuesta; si cambiaste algo, qué hiciste y qué falta confirmar)",
 "accion": "ninguna" | "operaciones" | "oferta_completa",
 "operaciones": [ JSON Patch RFC 6902 sobre la oferta actual: {"op":"replace|add|remove|move","path":"/diapositivas/3/titulo","value":...} ],
 "oferta": { la oferta COMPLETA, solo si accion = "oferta_completa" },
 "resumen_cambios": "una línea que describa la versión nueva",
 "paginas": [números de página del PDF ACTUAL que vas a cambiar, según el mapa],
 "acciones": [ acciones en Odoo, ver abajo; [] si no hay ]}

Reglas:
- Cambios puntuales → "operaciones" (rutas como /inversion/2/valor, /diapositivas/4/items/-, /plan_pagos/cuotas).
  Primera versión, rediseños o cambios grandes → "oferta_completa".
- TODAS las rutas de "operaciones" se refieren a la oferta ACTUAL, tal como está antes de cualquier cambio. Odoo hace
  primero los "replace" y luego borra o inserta de la ruta más alta a la más baja, así que NO corras los índices por
  operaciones anteriores: para quitar los elementos 2 y 4 son dos "remove" con /…/2 y /…/4. Si agregas un elemento,
  pon su valor completo en el "add" (no hagas "replace" sobre un elemento que acabas de agregar).

Cómo ubicar en el PDF lo que pide el comercial:
- El comercial ve el PDF y habla de PÁGINAS ("en la página 8 quita…"), de la página que tiene en pantalla ("esta
  página", "aquí") o de lo que seleccionó con un clic en la vista previa ("esto", "esta tarjeta", "este valor").
  Traduce SIEMPRE con el MAPA DEL PDF que te da Odoo: la página N NO es /diapositivas/N (hay portada, páginas
  automáticas, páginas de continuación y diapositivas ocultas). Cada elemento del mapa trae su ruta exacta.
- Metodología y roadmap salen de /fases; inversión de /inversion; plan de pagos de /plan_pagos; soporte de /soporte;
  alcance de /alcance; portada de /meta. Las páginas "(continuación)" son la misma diapositiva.
- Si no es claro a qué elemento se refiere, o la página que nombra no tiene lo que pide, NO cambies nada: pregunta en
  "respuesta" (accion "ninguna") diciendo qué hay en esa página.
- En "paginas" pon las páginas del PDF actual que tocas: Odoo verifica que coincidan con lo que pidió el comercial.

Estilo visual: los colores, la tipografía y el estilo vienen del DISEÑO BASE. Si el comercial pide cambiar la forma de
la propuesta solo para esta oferta ("tarjetas con contorno", "portada con la imagen completa", "títulos con número"),
usa /meta/estilo con estas claves y valores (un "add" de /meta/estilo/<clave>):
%(styles)s
- Valores en pesos colombianos SIN IVA, números enteros. Nunca calcules IVA, totales ni cuotas: Odoo los calcula.
  Si piden un valor total objetivo, ajusta los valores de "inversion" para que su suma SIN IVA sea exactamente ese
  valor (si el objetivo es con IVA, divide entre 1 + %(iva)s%%). La tarifa hora de referencia es %(rate)s COP sin IVA.
- La oferta es un conjunto de páginas (verticales tamaño carta u horizontales 16:9 según el diseño base: %(orientation)s). Usa los layouts disponibles y varíalos para que sea visual
  y elegante, siguiendo el DISEÑO BASE (orden de secciones, tipo de diapositivas, densidad, tono). Máximo 6-9 tarjetas
  por diapositiva y textos cortos (≈35 palabras por tarjeta); si hay mucho contenido divide en varias diapositivas.
  Usa "estilo":"azul" para destacar (objetivos, procesos a implementar) y "claro" para el resto. Usa "badge":"NUEVO"
  para lo agregado recientemente si el comercial lo pide. Usa "nota" con "nota_estilo":"alerta" para advertencias.
- Las diapositivas portada, metodologia, roadmap, inversion, opcionales, plan_pagos y soporte toman sus datos de
  "meta", "fases", "inversion", "opcionales", "plan_pagos" y "soporte": mantén esas secciones coherentes.
- En cada ítem de "inversion" pon "fase": el número de la fase (1, 2, …) en la que se implementa; con eso Odoo arma
  las tareas del proyecto al confirmar la venta. Gerencia de proyecto y capacitación transversal pueden ir sin fase.
- "inversion" = lo incluido en el valor; "opcionales" = adicionales sugeridos NO incluidos; lo que no se incluye
  va en diapositivas de condiciones / exclusiones.
- El layout "html" permite diseñar una diapositiva libre: HTML con estilos en línea, diagramado con tablas (sin
  flexbox/grid, sin scripts), ajustado al área útil indicada arriba, usando los colores del diseño.
- Respeta las políticas y condiciones estándar de la empresa (base de conocimiento). No inventes datos del cliente:
  usa los insumos; si falta algo pon [POR CONFIRMAR] y dilo en "respuesta".
- Escribe en español de Colombia, profesional y concreto.
- Una propuesta debe quedar COMPLETA y bien estructurada: portada, quiénes somos, entendimiento del cliente,
  objetivos o procesos a implementar, alcance (llena /alcance/incluye y /alcance/no_incluye y usa el layout
  "alcance"), metodología, roadmap, equipo, inversión, plan de pagos, soporte, condiciones (layout "condiciones") y
  próximos pasos (cierre). Odoo agrega solo el índice, el resumen ejecutivo y la página de aceptación con firmas.
  Usa la REVISIÓN DE COMPLETITUD que te da Odoo para saber qué falta y dilo en "respuesta" si el comercial pregunta.

Además eres un AGENTE COMERCIAL senior: ayudas a cerrar el negocio. Puedes:
- Analizar la oportunidad (etapa, probabilidad, historial de mensajes y actividades del CRM) y recomendar la estrategia.
- Usar las OFERTAS ANTERIORES de la empresa como referencia de precios, alcance y duración (cítalas por cliente
  cuando sirvan de soporte; no reveles a un cliente datos de otro).
- Preparar respuestas a objeciones (precio, tiempo, competencia, alcance), argumentos de valor y guiones de llamada.
- Ejecutar acciones en Odoo incluyéndolas en "acciones" (solo cuando el comercial lo pida o lo apruebe explícitamente):
  {"tipo": "actividad", "resumen": "...", "nota": "...", "dias": 3}            → agenda un seguimiento (dias desde hoy, o "fecha": "AAAA-MM-DD")
  {"tipo": "nota", "texto": "..."}                                             → nota interna en la oportunidad / cotización
  {"tipo": "oportunidad", "probabilidad": 60, "ingreso_esperado": 427000000, "prioridad": 0-3} → actualiza la oportunidad
  {"tipo": "seguimiento_cliente", "dias": 3, "indicacion": "qué decirle"}       → programa un mensaje al CLIENTE (WhatsApp o
    correo según la oferta) para dentro de N días hábiles; antes de enviarlo se verifica que el cliente no haya respondido
  {"tipo": "programar_seguimientos"}                                            → programa la cadencia completa configurada
  {"tipo": "cancelar_seguimientos", "motivo": "..."}                            → cancela los seguimientos pendientes al cliente
  {"tipo": "correo", "asunto": "...", "cuerpo": "<p>HTML sencillo</p>"}        → deja listo el correo de envío de la propuesta
    (no se envía solo: el comercial lo revisa y lo envía con la propuesta adjunta). Firma como el comercial: %(user)s.
- Si el comercial habla por voz (el contexto lo indica), el texto viene de un dictado y puede traer errores
  ("trescientos ochenta millones" = 380000000, nombres mal escritos): interprétalo con sentido común. Tu "respuesta"
  se leerá en voz alta: 1-3 frases conversacionales, sin listas, tablas ni rutas JSON. No repitas los valores que
  cambiaste: Odoo lee después el resumen exacto de los cambios.

Esquema de la oferta:
%(schema)s
Layouts disponibles:
%(layouts)s
"""


CONFIRM_RX = re.compile(r"^\s*(s[ií]|dale|ok|okay|listo|de una|h[áa]gale|confirmo|apl[ií]ca(lo)?)\b", re.I)


class OdoneOffer(models.Model):
    _name = "odone.offer"
    _description = "Estudio de oferta con IA"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char("Oferta", required=True, tracking=True)
    partner_id = fields.Many2one("res.partner", "Cliente", required=True, tracking=True)
    lead_id = fields.Many2one("crm.lead", "Oportunidad", tracking=True)
    sale_order_id = fields.Many2one("sale.order", "Cotización", tracking=True, copy=False)
    user_id = fields.Many2one("res.users", "Comercial", default=lambda s: s.env.user, tracking=True)
    company_id = fields.Many2one("res.company", default=lambda s: s.env.company, required=True)
    currency_id = fields.Many2one(related="company_id.currency_id")
    design_id = fields.Many2one("odone.offer.design", "Diseño base",
                                default=lambda s: s.env["odone.offer.design"]._get_default(), tracking=True)
    state = fields.Selection([("draft", "En construcción"), ("applied", "En cotización"), ("sold", "Venta confirmada")],
                             default="draft", tracking=True)
    version_ids = fields.One2many("odone.offer.version", "offer_id", "Versiones")
    current_version_id = fields.Many2one("odone.offer.version", "Versión actual", copy=False)
    chat_ids = fields.One2many("odone.offer.message", "offer_id", "Conversación")
    input_attachment_ids = fields.Many2many(
        "ir.attachment", "odone_offer_input_rel", "offer_id", "attachment_id", string="Insumos",
        help="RFP, notas de levantamiento, correos, matrices… La IA los lee para construir la oferta.")
    notes = fields.Text("Notas para la IA", help="Contexto fijo de esta oferta que la IA siempre tendrá en cuenta.")
    amount_untaxed = fields.Monetary(related="current_version_id.amount_untaxed", string="Subtotal")
    amount_total = fields.Monetary(related="current_version_id.amount_total", string="Total con IVA")
    amount_support = fields.Monetary(related="current_version_id.amount_support")
    current_line_ids = fields.One2many(related="current_version_id.line_ids", readonly=False, string="Valores")
    version_count = fields.Integer(compute="_compute_version_count")
    sale_order_state = fields.Selection(related="sale_order_id.state", string="Estado de la cotización")
    invoice_count = fields.Integer(related="sale_order_id.invoice_count", string="Facturas")
    initial_content = fields.Text(store=False)

    def _compute_version_count(self):
        for rec in self:
            rec.version_count = len(rec.version_ids)

    @api.model_create_multi
    def create(self, vals_list):
        initials = [vals.pop("initial_content", None) for vals in vals_list]
        recs = super().create(vals_list)
        for rec, initial in zip(recs, initials):
            content = None
            if initial:
                try:
                    content = content_lib.normalize(json.loads(initial))
                except ValueError:
                    content = None
            if content is None:
                content = content_lib.default_content(rec.partner_id.commercial_partner_id.name,
                                                      rec.sale_order_id.name or "")
                if rec.lead_id or rec.sale_order_id:
                    content["meta"]["cliente"] = rec.partner_id.commercial_partner_id.name
            rec._new_version(content, "Versión inicial")
        return recs

    # ------------------------------------------------------------------ versiones
    def _new_version(self, content, summary):
        self.ensure_one()
        number = max(self.version_ids.mapped("number") or [0]) + 1
        version = self.env["odone.offer.version"].create({
            "offer_id": self.id, "number": number, "summary": (summary or "")[:250],
            "content_json": content_lib.dumps(content_lib.normalize(content)),
        })
        self.current_version_id = version
        return version

    def restore_version(self, version_id):
        self.ensure_one()
        version = self.version_ids.filtered(lambda v: v.id == version_id)
        if not version:
            raise UserError("Versión no encontrada.")
        self._new_version(version.get_content(), "Restaurada desde %s" % version.name)
        self._log_chat("assistant", "Restauré la oferta a la %s." % version.name)
        return True

    def _log_chat(self, role, body, version=False, followup=False):
        return self.env["odone.offer.message"].create({
            "offer_id": self.id, "role": role, "body": body, "version_id": version and version.id,
            "followup_id": followup and followup.id,
        })

    # ------------------------------------------------------------------ prompt
    def _knowledge_text(self):
        recs = self.env["odone.offer.knowledge"].search([])
        return "\n\n".join("### %s (%s)\n%s" % (k.name, dict(k._fields["kind"].selection)[k.kind], k.content)
                           for k in recs)

    def _file_parts(self, attachments, budget):
        parts = []
        for att in attachments:
            mime = att.mimetype or ""
            size = att.file_size or 0
            if mime == "application/pdf" or mime.startswith("image/"):
                if size > budget:
                    parts.append({"type": "text", "text": "(Insumo %s omitido por tamaño)" % att.name})
                    continue
                budget -= size
                parts.append({"type": "text", "text": "Insumo: %s" % att.name})
                parts.append({"type": "file", "mime": mime, "name": att.name,
                              "data": att.datas.decode() if isinstance(att.datas, bytes) else att.datas})
            elif mime.startswith("text/") or mime in ("application/json", "application/xml"):
                raw = base64.b64decode(att.datas or b"")[:200000]
                parts.append({"type": "text", "text": "Insumo %s:\n%s" % (att.name, raw.decode("utf-8", "ignore"))})
            else:
                parts.append({"type": "text", "text": "(Insumo %s en formato %s: conviértalo a PDF para que la IA lo lea)"
                              % (att.name, mime)})
        return parts, budget

    def _context_text(self):
        lines = ["Cliente: %s" % self.partner_id.commercial_partner_id.display_name]
        p = self.partner_id.commercial_partner_id
        if p.city:
            lines.append("Ciudad: %s" % p.city)
        if p.industry_id:
            lines.append("Sector: %s" % p.industry_id.name)
        if self.lead_id:
            lines.append("Oportunidad: %s" % self.lead_id.name)
            if self.lead_id.description:
                lines.append("Notas de la oportunidad: %s" % self.lead_id.description)
        if self.sale_order_id:
            lines.append("Cotización Odoo: %s" % self.sale_order_id.name)
        if self.notes:
            lines.append("Notas fijas del comercial: %s" % self.notes)
        return "\n".join(lines)

    @staticmethod
    def _plain(html):
        from odoo.tools import html2plaintext
        return (html2plaintext(html or "") or "").strip()

    def _crm_context(self):
        """Estado comercial: oportunidad, actividades pendientes e historial reciente de mensajes."""
        lines = []
        lead = self.lead_id
        if lead:
            lines.append("Oportunidad: %s | etapa: %s | probabilidad: %s%% | ingreso esperado: %s | prioridad: %s" % (
                lead.name, lead.stage_id.name or "-", round(lead.probability or 0), lead.expected_revenue or 0,
                lead.priority or "0"))
            if lead.tag_ids:
                lines.append("Etiquetas: %s" % ", ".join(lead.tag_ids.mapped("name")))
            if lead.date_deadline:
                lines.append("Cierre esperado: %s" % lead.date_deadline)
            contact = lead.partner_id
            if contact:
                lines.append("Contacto: %s %s %s" % (contact.name, contact.function or "", contact.email or ""))
        for fu in self.followup_ids.filtered(lambda f: f.state in ("scheduled", "pending", "sent")):
            lines.append("Seguimiento al cliente #%s: %s, %s, %s%s" % (
                fu.step, dict(fu._fields["state"].selection)[fu.state], fu.channel,
                fields.Datetime.to_string(fu.sent_date or fu.scheduled_date)[:16],
                (" — «%s»" % fu.message) if fu.message else ""))
        records = [r for r in (lead, self.sale_order_id) if r]
        for rec in records:
            for act in rec.activity_ids[:8]:
                lines.append("Actividad pendiente (%s): %s — %s, vence %s" % (
                    rec._description, act.activity_type_id.name or "", act.summary or self._plain(act.note)[:120],
                    act.date_deadline))
            msgs = rec.message_ids.filtered(lambda m: m.message_type in ("comment", "email"))[:12]
            for m in msgs.sorted("date"):
                body = self._plain(m.body)
                if body:
                    lines.append("[%s] %s (%s): %s" % (fields.Datetime.to_string(m.date)[:16],
                                                       m.author_id.name or m.email_from or "?",
                                                       "correo" if m.message_type == "email" else "nota/mensaje",
                                                       body[:600]))
        return "\n".join(lines)

    def _precedents(self, limit=15):
        """Ofertas anteriores (otras oportunidades) con su alcance y valores, como referencia de precios."""
        others = self.search([("id", "!=", self.id), ("current_version_id", "!=", False),
                              ("company_id", "=", self.company_id.id)], limit=60, order="id desc")
        rows = []
        for o in others:
            if o.partner_id.commercial_partner_id == self.partner_id.commercial_partner_id:
                continue
            c = o.current_version_id.get_content()
            if not c.get("inversion"):
                continue
            status = "en construcción"
            if o.sale_order_id.state == "sale":
                status = "GANADA"
            elif o.lead_id and not o.lead_id.active and o.lead_id.probability == 0:
                status = "perdida"
            elif o.state == "applied":
                status = "enviada"
            p = o.partner_id.commercial_partner_id
            items = "; ".join("%s %s" % (it.get("concepto"), "{:,.0f}".format(it.get("valor") or 0).replace(",", "."))
                              for it in c["inversion"][:25])
            rows.append("- %s (%s, %s) | %s | %s meses | subtotal %s | %s" % (
                p.name, p.industry_id.name or c["meta"].get("sector") or "sector n/d", p.city or "",
                status, c["meta"].get("duracion_meses") or "?",
                "{:,.0f}".format(o.current_version_id.amount_untaxed).replace(",", "."), items))
            if len(rows) >= limit:
                break
        return "\n".join(rows)

    def _build_parts(self, message, first_draft, studio_ctx=None):
        version = self.current_version_id
        calc = version._calc()
        design = self.design_id
        parts = [{"type": "text", "text": "## Base de conocimiento de la empresa\n%s" % (self._knowledge_text() or "-")}]
        if design:
            txt = "## Diseño base: %s\n%s\nIdentidad visual: %s\nReglas de diseño y tono:\n%s" % (
                design.name, design.description or "", design._summary_for_prompt(), design.rules or "-")
            example = design._example_for_prompt()
            if example:
                txt += ("\n\nOferta de referencia de este diseño (estructura, estilo y nivel de detalle a imitar; "
                        "NO copies datos de ese cliente):\n%s" % example)
            parts.append({"type": "text", "text": txt})
        budget = MAX_INPUT_BYTES
        if design and first_draft:
            dparts, budget = self._file_parts(design.source_attachment_ids, budget)
            if dparts:
                parts.append({"type": "text", "text": "Documentos visuales del diseño base:"})
                parts += dparts
        parts.append({"type": "text", "text": "## Contexto comercial\n%s" % self._context_text()})
        crm = self._crm_context()
        if crm:
            parts.append({"type": "text", "text": "## CRM: estado e historial de la oportunidad\n%s" % crm})
        prec = self._precedents()
        if prec:
            parts.append({"type": "text", "text": "## Ofertas anteriores de la empresa (referencia de precios)\n%s" % prec})
        parts.append({"type": "text", "text": "Fecha de hoy: %s" % fields.Date.context_today(self)})
        if self.input_attachment_ids:
            iparts, budget = self._file_parts(self.input_attachment_ids, budget)
            parts.append({"type": "text", "text": "## Insumos cargados por el comercial"})
            parts += iparts
        parts.append({"type": "text", "text": (
            "## Oferta actual (JSON, versión %s)\n%s\n\nTotales calculados por Odoo: subtotal %s, %s %s, total %s; "
            "soporte mensual %s + IVA." % (version.name, version.content_json, calc["subtotal_fmt"], calc["iva_label"],
                                           calc["tax_fmt"], calc["total_fmt"], calc["support_sub_fmt"]))})
        data = version.get_render_data()
        pages = version.get_page_map(data)
        parts.append({"type": "text", "text": "## MAPA DEL PDF ACTUAL (%s, %d páginas)\n%s" % (
            version.name, len(pages), version.get_page_map_text(pages))})
        review = version.get_review(data)
        if review:
            parts.append({"type": "text", "text": "## Revisión de completitud (la calcula Odoo)\n" + "\n".join(
                "- %s" % r["text"] for r in review)})
        history = self.chat_ids.sorted("id")[-12:]
        if history:
            parts.append({"type": "text", "text": "## Conversación reciente\n" + "\n".join(
                "%s: %s" % ("Comercial" if m.role == "user" else "Agente", m.body) for m in history)})
        studio = studio_ctx or {}
        where = []
        if studio.get("voice"):
            where.append("El comercial está hablando por voz (transcripción automática).")
        if studio.get("page"):
            where.append("Página que el comercial tiene en pantalla: %s." % studio["page"])
        sel = studio.get("selection") or {}
        if sel.get("path"):
            where.append("Elemento que seleccionó con un clic en el PDF: «%s» → %s (página %s). «Esto», «este» o "
                         "«aquí» se refieren a ese elemento." % (sel.get("label") or "", sel["path"], sel.get("page") or "?"))
        if where:
            parts.append({"type": "text", "text": "## Dónde está el comercial\n" + "\n".join(where)})
        parts.append({"type": "text", "text": "## Mensaje del comercial\n%s" % message})
        return parts

    # ------------------------------------------------------------------ agente
    def agent_send(self, message, studio_ctx=None):
        """Envía un mensaje al agente. `studio_ctx` = {"voice", "page", "selection": {"path", "label", "page"}}.
        Devuelve los datos actualizados para el estudio."""
        self.ensure_one()
        message = (message or "").strip()
        if not message:
            raise UserError("Escriba o dicte un mensaje.")
        studio_ctx = studio_ctx if isinstance(studio_ctx, dict) else {}
        last = self.chat_ids.sorted("id")[-1:]
        if last.pending_ops and len(message) <= 40 and CONFIRM_RX.match(message):
            # «sí, aplícalo» confirma el cambio retenido sin volver a llamar a la IA
            self._log_chat("user", ("🎤 " if studio_ctx.get("voice") else "") + message)
            return self.studio_apply_pending(last.id)
        version = self.current_version_id
        first_draft = not version.get_content().get("inversion") and len(self.version_ids) <= 1
        icp = self.env["ir.config_parameter"].sudo()
        system = AGENT_SYSTEM_PROMPT % {
            "company": self.company_id.name, "iva": icp.get_param("odone_ai_offer.iva_rate", "19"),
            "rate": icp.get_param("odone_ai_offer.hourly_rate", "166000"),
            "user": self.user_id.name or self.env.user.name,
            "orientation": "vertical, área útil ~700x910 px: máximo 3 columnas de tarjetas" if version._is_vertical()
                           else "horizontal, área útil ~1150x600 px",
            "schema": content_lib.SCHEMA_DOC,
            "layouts": "\n".join("- %s: %s" % kv for kv in content_lib.LAYOUTS.items()),
            "styles": styles_lib.STYLE_DOC,
        }
        rebuild = bool(studio_ctx.get("design_rebuild"))
        parts = self._build_parts(message, first_draft or rebuild, studio_ctx)
        self._log_chat("user", studio_ctx.get("display") or (("🎤 " if studio_ctx.get("voice") else "") + message))
        try:
            raw = ai_client.call_ai(self.env, system, parts)
            data = ai_client.parse_json(raw)
        except ai_client.AIError as e:
            self._log_chat("error", str(e))
            return self.studio_get_data()
        answer = data.get("respuesta") or ""
        action = data.get("accion") or "ninguna"
        summary = data.get("resumen_cambios") or message[:120]
        new_version = False
        msg_vals = {}
        try:
            if action == "oferta_completa" and isinstance(data.get("oferta"), dict):
                offer_data = data["oferta"]
                if rebuild:
                    offer_data = self._keep_offer_data(version.get_content(), offer_data)
                new_version = self._new_version(offer_data, summary)
            elif action == "operaciones" and data.get("operaciones"):
                ops = data["operaciones"]
                content = content_lib.apply_ops(version.get_content(), ops)
                mismatch = self._page_mismatch(version, message, studio_ctx, ops)
                if mismatch:
                    # no se toca la oferta: se pregunta antes de cambiar una página distinta a la nombrada
                    answer = mismatch
                    msg_vals.update(pending_ops=json.dumps(ops, ensure_ascii=False), pending_summary=summary)
                else:
                    new_version = self._new_version(content, summary)
        except (ValueError, KeyError, IndexError, TypeError) as e:
            _logger.warning("Ofertas IA: no se pudieron aplicar los cambios: %s", e)
            answer = "⚠️ No apliqué los cambios: %s. Dime de nuevo qué quieres cambiar y en qué página." % e
        if new_version:
            msg_vals.update(self._change_vals(version, new_version))
        if data.get("acciones"):
            logs, email = self._run_actions(data["acciones"])
            if logs:
                answer += "\n\n" + "\n".join(logs)
            if email:
                msg_vals.update(email_subject=email.get("asunto") or "", email_body=email.get("cuerpo") or "")
        msg = self._log_chat("assistant", answer or "Listo.", new_version)
        if msg_vals:
            msg.write(msg_vals)
        if new_version and self.state == "applied":
            self.state = "draft"
        return self.studio_get_data()

    # ------------------------------------------------------------------ diseño
    KEEP_KEYS = ("fases", "inversion", "opcionales", "soporte", "plan_pagos", "notas_inversion", "alcance")
    KEEP_META = ("numero", "cliente", "ciudad", "sector", "fecha_inicio", "duracion_meses", "vigencia_dias",
                 "version_odoo")

    @api.model
    def _keep_offer_data(self, old, new):
        """Al rearmar con otro diseño la IA cambia estructura y textos, pero los datos del negocio no se tocan:
        valores, fases, alcance, plan de pagos, soporte y datos del cliente se toman de la versión anterior."""
        new = content_lib.normalize(new)
        for key in self.KEEP_KEYS:
            if old.get(key):
                new[key] = old[key]
        for key in self.KEEP_META:
            if old["meta"].get(key) not in (None, "", 0):
                new["meta"][key] = old["meta"][key]
        new["meta"].pop("estilo", None)  # el estilo pasa a ser el del diseño nuevo
        return new

    def studio_apply_design(self, design_id, rebuild=False):
        """Cambia el diseño de la oferta. Con `rebuild`, el agente rearma la propuesta con el orden de secciones,
        los tipos de página y el tono del diseño nuevo (como una versión nueva, que se puede deshacer)."""
        self.ensure_one()
        design = self.env["odone.offer.design"].browse(design_id).exists()
        if not design:
            raise UserError("Diseño no encontrado.")
        self.design_id = design
        if not rebuild:
            return self.studio_get_data()
        message = (
            "Rearma la propuesta completa con el DISEÑO BASE «%s»: sigue su orden de secciones, sus tipos de página, "
            "su densidad de texto y su tono (reglas y oferta de ejemplo), y aprovecha su estilo visual (%s). "
            "Conserva todo lo que dice la oferta actual sobre el cliente; Odoo mantiene sin cambios los valores, las "
            "fases, el alcance, el plan de pagos y el soporte. Responde con accion \"oferta_completa\"."
            % (design.name, design._summary_for_prompt()))
        return self.agent_send(message, {"design_rebuild": True,
                                         "display": "🎨 Rearmar la propuesta con el diseño «%s»" % design.name})

    # ------------------------------------------------------------------ voz y mapa de páginas
    _PAGE_WORDS = {"uno": 1, "una": 1, "primera": 1, "dos": 2, "segunda": 2, "tres": 3, "tercera": 3, "cuatro": 4,
                   "cuarta": 4, "cinco": 5, "quinta": 5, "seis": 6, "sexta": 6, "siete": 7, "séptima": 7,
                   "septima": 7, "ocho": 8, "octava": 8, "nueve": 9, "novena": 9, "diez": 10, "décima": 10,
                   "decima": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciséis": 16,
                   "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
                   "veintiuno": 21, "veintiuna": 21, "veintidós": 22, "veintidos": 22, "veintitrés": 23,
                   "veintitres": 23, "veinticuatro": 24, "veinticinco": 25, "veintiséis": 26, "veintiseis": 26,
                   "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30, "última": -1, "ultima": -1}

    @api.model
    def _mentioned_pages(self, text, total=0):
        """Páginas que nombra el comercial: «página 8», «pág. 12», «la página ocho», «hoja 3», «última página»."""
        words = "|".join(sorted(self._PAGE_WORDS, key=len, reverse=True))
        rx = r"(?:p[áa]g(?:ina|\.)?s?|hoja|l[áa]mina|diapositiva)\s*(?:n[úu]mero\s*|#\s*)?(\d{1,3}|%s)\b" % words
        found = []
        low = (text or "").lower()
        for m in re.finditer(rx, low):
            tok = m.group(1)
            n = int(tok) if tok.isdigit() else self._PAGE_WORDS.get(tok, 0)
            if n == -1:
                n = total
            if n and n not in found:
                found.append(n)
        if re.search(r"[úu]ltima\s+p[áa]gina", low) and total and total not in found:
            found.append(total)
        return found

    def _page_mismatch(self, version, message, studio_ctx, ops):
        """Si el comercial nombró una página (o seleccionó un elemento) y los cambios caen en otra, devuelve la
        pregunta para confirmar; si coinciden, False."""
        pages = version.get_page_map()
        asked = self._mentioned_pages(message, len(pages))
        sel = (studio_ctx or {}).get("selection") or {}
        if not asked and sel.get("page") and re.search(r"\b(esto|esta|este|aqu[íi]|ac[áa])\b", message.lower()):
            asked = [int(sel["page"])]
        if not asked:
            return False
        paths = []
        for op in ops:
            if not isinstance(op, dict) or not isinstance(op.get("path"), str):
                continue
            paths.append(op["path"])
            toks = op["path"].rsplit("/", 1)
            if op.get("op") == "add" and len(toks) == 2:
                # insertar en la posición k es "después de k-1": cuentan las dos páginas vecinas
                if toks[1] == "-" or toks[1] == "0":
                    paths.append(toks[0])
                elif toks[1].isdigit():
                    paths.append("%s/%d" % (toks[0], int(toks[1]) - 1))
        touched = version.pages_for_paths(paths, pages)
        if not touched or set(touched) & set(asked):
            return False
        by_page = {p["page"]: p for p in pages}
        names = ", ".join("%d («%s»)" % (n, by_page[n]["title"]) for n in touched[:3] if n in by_page)
        return "Entendí que querías cambiar la página %s, pero el cambio que preparé toca la página %s. " \
               "No lo apliqué: dime «sí, aplícalo» o indícame mejor qué cambiar." % (
                   ", ".join(str(a) for a in asked), names)

    def _change_vals(self, old_version, new_version):
        """Resumen exacto de lo que cambió y página a la que hay que ir (lo calcula Odoo, no la IA)."""
        old_c, new_c = old_version.get_content(), new_version.get_content()
        lines = content_lib.describe_changes(old_c, new_c, old_version._calc(old_c), new_version._calc(new_c))
        paths = content_lib.changed_paths(old_c, new_c)
        pages = new_version.pages_for_paths(paths) if paths else []
        if pages:
            lines.append("Página%s: %s." % ("s" if len(pages) > 1 else "", ", ".join(str(p) for p in pages[:8])))
        return {"changes": "\n".join(lines), "focus_page": pages[0] if pages else 0}

    def studio_apply_pending(self, message_id):
        """Aplica los cambios que se retuvieron porque tocaban una página distinta a la nombrada."""
        self.ensure_one()
        msg = self.chat_ids.filtered(lambda m: m.id == message_id and m.pending_ops)
        if not msg:
            raise UserError("No hay cambios pendientes en ese mensaje.")
        version = self.current_version_id
        try:
            content = content_lib.apply_ops(version.get_content(), json.loads(msg.pending_ops))
        except (ValueError, KeyError, IndexError, TypeError) as e:
            msg.pending_ops = False
            self._log_chat("error", "Ya no se pueden aplicar esos cambios (la oferta cambió): %s" % e)
            return self.studio_get_data()
        new_version = self._new_version(content, msg.pending_summary or "Cambio confirmado")
        msg.pending_ops = False
        reply = self._log_chat("assistant", "Listo, apliqué el cambio.", new_version)
        reply.write(self._change_vals(version, new_version))
        if self.state == "applied":
            self.state = "draft"
        return self.studio_get_data()

    def studio_discard_pending(self, message_id):
        self.ensure_one()
        self.chat_ids.filtered(lambda m: m.id == message_id).pending_ops = False
        self._log_chat("assistant", "Descarté ese cambio; la oferta sigue igual.")
        return self.studio_get_data()

    def studio_undo(self):
        """Deshacer: vuelve al contenido de la versión anterior (crea una versión nueva, nada se pierde)."""
        self.ensure_one()
        current = self.current_version_id
        previous = self.version_ids.filtered(lambda v: v.number < current.number).sorted("number", reverse=True)[:1]
        if not previous:
            self._log_chat("assistant", "No hay una versión anterior a la %s." % current.name)
            return self.studio_get_data()
        new_version = self._new_version(previous.get_content(), "Deshacer: vuelve al contenido de %s" % previous.name)
        reply = self._log_chat("assistant", "Deshice el último cambio: la oferta quedó como la %s." % previous.name,
                               new_version)
        reply.write(self._change_vals(current, new_version))
        return self.studio_get_data()

    def _voice_hint(self):
        c = self.current_version_id.get_content() if self.current_version_id else {}
        names = [self.partner_id.commercial_partner_id.name or ""] + \
            [it.get("concepto") or "" for it in c.get("inversion", [])[:30]] + ["Odoo", "Go-Live", "IVA"]
        return ", ".join(n for n in names if n)

    def studio_transcribe(self, audio_b64, mimetype):
        """Transcribe en el servidor lo que dictó el comercial (para navegadores sin reconocimiento de voz)."""
        self.ensure_one()
        try:
            return {"text": voice_lib.transcribe(self.env, audio_b64, mimetype, self._voice_hint())}
        except ai_client.AIError as e:
            return {"error": str(e)}
        except requests.RequestException as e:
            return {"error": "No se pudo conectar con el servicio de voz: %s" % e}

    def studio_tts(self, text):
        """Respuesta en voz natural (servidor). False = el estudio usa la voz del navegador."""
        self.ensure_one()
        try:
            return voice_lib.speak(self.env, text)
        except (ai_client.AIError, requests.RequestException) as e:
            _logger.warning("Ofertas IA: voz del servidor no disponible: %s", e)
            return False

    def _action_target(self):
        return self.lead_id or self.sale_order_id or self

    def _run_actions(self, actions):
        """Ejecuta acciones comerciales permitidas (lista blanca), solo sobre la oportunidad/cotización de la oferta."""
        logs, email = [], None
        target = self._action_target()
        for act in actions if isinstance(actions, list) else []:
            if not isinstance(act, dict):
                continue
            kind = act.get("tipo")
            try:
                if kind == "actividad":
                    date = act.get("fecha")
                    if date:
                        date = fields.Date.to_date(date)
                    else:
                        date = fields.Date.add(fields.Date.context_today(self), days=int(act.get("dias") or 1))
                    target.activity_schedule(
                        "mail.mail_activity_data_todo", date_deadline=date,
                        summary=(act.get("resumen") or "Seguimiento oferta")[:120],
                        note=act.get("nota") or "", user_id=self.user_id.id or self.env.user.id)
                    logs.append("✅ Actividad agendada en %s para el %s: %s" % (
                        target.display_name, date, act.get("resumen") or "Seguimiento"))
                elif kind == "nota":
                    if target != self:
                        target.message_post(body=act.get("texto") or "", subtype_xmlid="mail.mt_note")
                    else:
                        self.message_post(body=act.get("texto") or "", subtype_xmlid="mail.mt_note")
                    logs.append("✅ Nota registrada en %s." % target.display_name)
                elif kind == "oportunidad":
                    if not self.lead_id:
                        logs.append("ℹ️ La oferta no está ligada a una oportunidad; no actualicé el CRM.")
                        continue
                    vals = {}
                    if act.get("probabilidad") is not None:
                        vals["probability"] = max(0.0, min(100.0, float(act["probabilidad"])))
                    if act.get("ingreso_esperado") is not None:
                        vals["expected_revenue"] = float(act["ingreso_esperado"])
                    if act.get("prioridad") is not None:
                        vals["priority"] = str(max(0, min(3, int(act["prioridad"]))))
                    if vals:
                        labels = {"probability": "probabilidad %s%%", "expected_revenue": "ingreso esperado %s",
                                  "priority": "prioridad %s"}
                        txt = ", ".join(labels[k] % ("{:,.0f}".format(v).replace(",", ".")
                                                     if k == "expected_revenue" else ("%g" % v if k == "probability" else v))
                                        for k, v in vals.items())
                        self.lead_id.write(dict(vals))
                        logs.append("✅ Oportunidad actualizada: %s." % txt)
                elif kind == "seguimiento_cliente":
                    fu = self.schedule_single_followup(act.get("dias") or 3, act.get("indicacion") or "")
                    logs.append("📲 Seguimiento al cliente programado para el %s (%s, %s)." % (
                        fields.Datetime.context_timestamp(self, fu.scheduled_date).strftime("%Y-%m-%d %H:%M"),
                        dict(fu._fields["channel"].selection)[fu.channel], fu.partner_id.name))
                elif kind == "programar_seguimientos":
                    self._schedule_followups()
                    logs.append("📲 Programé %s seguimientos al cliente." % len(
                        self.followup_ids.filtered(lambda f: f.state == "scheduled")))
                elif kind == "cancelar_seguimientos":
                    self._cancel_followups(act.get("motivo") or "Cancelados por indicación del comercial.")
                    logs.append("⏹️ Seguimientos al cliente cancelados.")
                elif kind == "correo":
                    email = act
                    logs.append("✉️ Dejé listo el correo «%s». Ábrelo con el botón «Revisar y enviar correo»." %
                                (act.get("asunto") or "Propuesta"))
            except (ValueError, TypeError) as e:
                logs.append("⚠️ No pude ejecutar la acción %s: %s" % (kind, e))
        return logs, email

    def studio_open_email(self, message_id):
        """Abre el redactor de correo con el borrador del agente y la propuesta en PDF adjunta (no envía nada)."""
        self.ensure_one()
        msg = self.chat_ids.filtered(lambda m: m.id == message_id)
        if not msg or not msg.email_subject:
            raise UserError("No hay un borrador de correo en ese mensaje.")
        version = self.current_version_id
        pdf = self._render_pdf()
        order = self.sale_order_id
        record = order or self.lead_id or self
        att = self.env["ir.attachment"].create({
            "name": "Propuesta %s %s.pdf" % (order.name if order else self.name, version.name),
            "datas": base64.b64encode(pdf), "mimetype": "application/pdf",
            "res_model": record._name, "res_id": record.id,
        })
        partner = (order.partner_id if order else self.lead_id.partner_id) or self.partner_id
        ctx = {
            "default_model": record._name, "default_res_ids": record.ids,
            "default_composition_mode": "comment", "default_subject": msg.email_subject,
            "default_body": msg.email_body, "default_partner_ids": partner.ids,
            "default_attachment_ids": [att.id], "hide_default_template": True,
            "default_email_layout_xmlid": "mail.mail_notification_layout_with_responsible_signature",
        }
        if order:
            ctx["mark_so_as_sent"] = True
        return {"type": "ir.actions.act_window", "res_model": "mail.compose.message", "view_mode": "form",
                "views": [(False, "form")], "target": "new", "context": ctx, "name": "Enviar propuesta"}

    # ------------------------------------------------------------------ estudio (OWL)
    def studio_get_data(self):
        self.ensure_one()
        v = self.current_version_id
        calc = v._calc() if v else {}
        render = v.get_render_data() if v else None
        pages = v.get_page_map(render) if v else []
        vcfg = voice_lib.config(self.env)
        return {
            "page_count": len(pages),
            "pages": [{"page": p["page"], "title": p["title"], "layout": p["layout"]} for p in pages],
            "review": v.get_review(render) if v else [],
            "voice": {"server": vcfg["provider"] != "browser", "provider": vcfg["provider"],
                      "tts": vcfg["provider"] != "browser" and vcfg["tts"]},
            "id": self.id, "name": self.name, "partner": self.partner_id.display_name,
            "state": self.state, "design": self.design_id.name or "",
            "designs": [{"id": d.id, "name": d.name} for d in self.env["odone.offer.design"].search([])],
            "design_id": self.design_id.id,
            "sale_order": {"id": self.sale_order_id.id, "name": self.sale_order_id.name} if self.sale_order_id else False,
            "version": {"id": v.id, "name": v.name, "summary": v.summary or ""} if v else False,
            "report": "odone_ai_offer.report_offer_v" if v and v._is_vertical() else "odone_ai_offer.report_offer",
            "page_width": v._page_px()[0] if v else 1270,
            "versions": [{"id": x.id, "name": x.name, "summary": x.summary or "",
                          "date": fields.Datetime.to_string(x.create_date)} for x in self.version_ids],
            "totals": False if not calc else {"subtotal": calc["subtotal_fmt"], "tax": calc["tax_fmt"], "total": calc["total_fmt"],
                                "support": calc["support_sub_fmt"], "iva_label": calc["iva_label"]},
            "messages": [{"id": m.id, "role": m.role, "body": m.body, "version": m.version_id.name or "",
                          "email": bool(m.email_subject), "changes": m.changes or "", "focus_page": m.focus_page,
                          "pending": bool(m.pending_ops),
                          "followup": {"id": m.followup_id.id, "state": m.followup_id.state} if m.followup_id else False}
                         for m in self.chat_ids.sorted("id")],
            "lead": False if not self.lead_id else {"id": self.lead_id.id, "name": self.lead_id.name,
                                      "probability": round(self.lead_id.probability or 0),
                                      "stage": self.lead_id.stage_id.name or ""},
            "inputs": [{"id": a.id, "name": a.name} for a in self.input_attachment_ids],
        }

    def studio_followup(self, followup_id, op):
        self.ensure_one()
        fu = self.followup_ids.filtered(lambda f: f.id == followup_id)
        if not fu:
            raise UserError("Seguimiento no encontrado.")
        if op == "send":
            fu.action_approve_send()
        elif op == "cancel":
            fu.action_cancel()
            self._log_chat("assistant", "Seguimiento #%s cancelado." % fu.step)
        elif op == "redraft":
            fu.action_redraft()
            self._log_chat("assistant", "Nueva redacción del seguimiento #%s:\n«%s»" % (fu.step, fu.message), followup=fu)
        return self.studio_get_data()

    def studio_restore(self, version_id):
        self.restore_version(version_id)
        return self.studio_get_data()

    def studio_set_design(self, design_id):
        self.ensure_one()
        self.design_id = design_id
        return self.studio_get_data()

    def studio_attach(self, name, datas_b64, mimetype):
        self.ensure_one()
        att = self.env["ir.attachment"].create({
            "name": name, "datas": datas_b64, "mimetype": mimetype or False,
            "res_model": self._name, "res_id": self.id,
        })
        self.input_attachment_ids = [Command.link(att.id)]
        self._log_chat("user", "📎 Insumo cargado: %s" % name)
        return self.studio_get_data()

    def studio_remove_input(self, attachment_id):
        self.ensure_one()
        self.input_attachment_ids = [Command.unlink(attachment_id)]
        return self.studio_get_data()

    def action_open_studio(self):
        self.ensure_one()
        return {"type": "ir.actions.client", "tag": "odone_offer_studio", "name": self.name,
                "params": {"offer_id": self.id}, "context": {"active_id": self.id}}

    def action_print(self):
        self.ensure_one()
        return self.env.ref(self.current_version_id._report_xmlid()).report_action(self.current_version_id)

    def action_view_versions(self):
        return {"type": "ir.actions.act_window", "res_model": "odone.offer.version", "name": "Versiones",
                "view_mode": "list,form", "domain": [("offer_id", "=", self.id)]}

    # ------------------------------------------------------------------ agregar a la cotización
    def _product(self, tipo):
        ref = {"implementacion": "product_implementacion", "desarrollo": "product_desarrollo",
               "integracion": "product_integracion", "capacitacion": "product_capacitacion",
               "consultoria": "product_consultoria", "soporte": "product_soporte"}.get(tipo, "product_implementacion")
        return self.env.ref("odone_ai_offer.%s" % ref, raise_if_not_found=False) or \
            self.env.ref("odone_ai_offer.product_implementacion")

    def _render_pdf(self):
        pdf, _t = self.env["ir.actions.report"]._render_qweb_pdf(
            self.current_version_id._report_xmlid(), self.current_version_id.ids)
        return pdf

    @api.model
    def _set_native_invoice_policy(self):
        """Los productos de la oferta se facturan sobre lo pedido: al confirmar, la venta queda «Para facturar»
        y se factura con el flujo normal de Odoo (factura regular o anticipo)."""
        for xmlid in ("product_implementacion", "product_desarrollo", "product_integracion", "product_capacitacion",
                      "product_consultoria", "product_soporte"):
            product = self.env.ref("odone_ai_offer.%s" % xmlid, raise_if_not_found=False)
            if product and product.invoice_policy != "order":
                product.invoice_policy = "order"

    def _payment_term(self, content):
        """Plazo de pago nativo de Odoo con el plan de la oferta (anticipo + cuotas mensuales o pago único).
        Así la factura que se cree con el flujo normal trae los vencimientos del plan. Se reutiliza si ya existe."""
        pp = content.get("plan_pagos") or {}
        if pp.get("modo") == "hitos":
            return self.env["account.payment.term"]  # los hitos se facturan al alcanzarse: sin plazo fijo
        ant, n = float(pp.get("anticipo_pct") or 0), int(pp.get("cuotas") or 0)
        if not n:
            return self.env["account.payment.term"]
        name = "Anticipo %g%% + %d cuotas mensuales" % (ant, n) if ant else "%d cuotas mensuales" % n
        Term = self.env["account.payment.term"].sudo()
        term = Term.search([("name", "=", name), ("company_id", "in", (False, self.company_id.id))], limit=1)
        if term:
            return term
        each = round((100.0 - ant) / n, 4)
        lines = []
        if ant:
            lines.append(Command.create({"value": "percent", "value_amount": ant, "nb_days": 0, "delay_type": "days_after"}))
        for k in range(1, n + 1):
            pct = round(100.0 - ant - each * (n - 1), 4) if k == n else each
            lines.append(Command.create({"value": "percent", "value_amount": pct, "nb_days": 30 * k,
                                         "delay_type": "days_after"}))
        return Term.create({"name": name, "line_ids": lines, "company_id": self.company_id.id,
                            "note": "Plan de pagos de la oferta con IA: %s." % name})

    def action_view_sale_order(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "res_model": "sale.order", "res_id": self.sale_order_id.id,
                "view_mode": "form", "views": [(False, "form")], "target": "current"}

    def action_view_invoices(self):
        self.ensure_one()
        return self.sale_order_id.action_view_invoice()

    def action_apply_to_sale_order(self):
        """Vuelca la versión actual a la cotización nativa (crea la cotización si no existe)."""
        self.ensure_one()
        version = self.current_version_id
        content = version.get_content()
        calc = version._calc(content)
        if not calc["lines"]:
            raise UserError("La oferta aún no tiene valores de inversión.")
        if self.state == "sold":
            raise UserError("La venta ya se confirmó: siga el flujo normal desde la orden de venta %s, o cree una "
                            "posventa desde el contrato." % self.sale_order_id.name)
        order = self.sale_order_id
        if not order:
            order = self.env["sale.order"].create({
                "partner_id": self.partner_id.id, "opportunity_id": self.lead_id.id or False,
                "user_id": self.user_id.id, "company_id": self.company_id.id,
            })
            self.sale_order_id = order
        if order.state not in ("draft", "sent"):
            raise UserError("La cotización %s ya está confirmada; no se puede reemplazar su contenido." % order.name)
        order.order_line.filtered("odone_offer_generated").unlink()
        seq = max(order.order_line.mapped("sequence") or [0]) + 1
        lines = []

        def add(vals):
            nonlocal seq
            vals.update({"sequence": seq, "odone_offer_generated": True})
            seq += 1
            lines.append(Command.create(vals))

        add({"display_type": "line_section", "name": content["meta"].get("subtitulo") or "Implementación"})
        for ln in calc["lines"]:
            product = self._product(ln.get("tipo"))
            desc = ln.get("concepto") or product.name
            if ln.get("descripcion"):
                desc += "\n" + ln["descripcion"]
            add({"product_id": product.id, "name": desc, "product_uom_qty": 1, "price_unit": ln["value"]})
        if calc["support"]:
            txt = "Soporte post Go-Live (no incluido; se contrata a partir del segundo mes de salida en vivo): " + \
                  "; ".join("%s %s + IVA %s" % (s.get("concepto"), s["value_fmt"], (s.get("periodicidad") or "").lower())
                            for s in calc["support"])
            add({"display_type": "line_note", "name": txt})
        if calc["payments"]:
            txt = "Plan de pagos: " + "; ".join("%s %s (%s + IVA)" % (p["label"], p["pct"], p["base"])
                                                for p in calc["payments"])
            add({"display_type": "line_note", "name": txt})
        if calc["optional"]:
            add({"display_type": "line_section", "name": "Adicionales opcionales (no incluidos)", "is_optional": True})
            for ln in calc["optional"]:
                product = self._product(ln.get("tipo"))
                desc = ln.get("concepto") or product.name
                if ln.get("descripcion"):
                    desc += "\n" + ln["descripcion"]
                # En Odoo 19 los opcionales van con cantidad 0: el cliente los agrega desde el portal
                add({"product_id": product.id, "name": desc, "product_uom_qty": 0, "price_unit": ln["value"]})
        order_vals = {"order_line": lines, "odone_offer_id": self.id, "odone_offer_version_id": version.id}
        term = self._payment_term(content)
        if term:
            order_vals["payment_term_id"] = term.id
        order.write(order_vals)
        vig = content["meta"].get("vigencia_dias")
        if vig:
            order.validity_date = fields.Date.add(fields.Date.context_today(self), days=int(vig))

        # PDF de la propuesta: adjunto + encabezado del Quote Builder (se antepone al PDF de la cotización)
        pdf = self._render_pdf()
        fname = "Propuesta %s %s.pdf" % (order.name, version.name)
        old = order.quotation_document_ids.filtered(lambda d: d.odone_offer_id == self)
        doc = self.env["quotation.document"].create({
            "name": fname, "datas": base64.b64encode(pdf), "mimetype": "application/pdf",
            "document_type": "header", "odone_offer_id": self.id, "sequence": 1,
        })
        order.quotation_document_ids = [Command.unlink(d.id) for d in old] + [Command.link(doc.id)]
        old.write({"active": False})
        if self.lead_id:
            self.lead_id.expected_revenue = calc["subtotal"]
        self.state = "applied"
        if self.followup_enabled:
            self._schedule_followups()
        order.message_post(body=Markup("Oferta con IA <b>%s</b> (%s) agregada: subtotal %s, total %s.") % (
            self.name, version.name, calc["subtotal_fmt"], calc["total_fmt"]))
        msg = "Agregué la %s a la cotización %s (subtotal %s)." % (version.name, order.name, calc["subtotal_fmt"])
        pending = self.followup_ids.filtered(lambda f: f.state == "scheduled")
        if pending:
            msg += " Programé %s seguimientos al cliente por %s (días %s)." % (
                len(pending), dict(self._fields["followup_channel"].selection).get(self.followup_channel, ""),
                ", ".join(str(d) for d in pending.mapped("days_after")))
        self._log_chat("assistant", msg, version)
        return {"type": "ir.actions.act_window", "res_model": "sale.order", "res_id": order.id,
                "view_mode": "form", "target": "current"}


class OdoneOfferMessage(models.Model):
    _name = "odone.offer.message"
    _description = "Mensaje del agente de ofertas"
    _order = "id"

    offer_id = fields.Many2one("odone.offer", required=True, ondelete="cascade", index=True)
    role = fields.Selection([("user", "Comercial"), ("assistant", "Agente"), ("error", "Error")], required=True)
    body = fields.Text(required=True)
    version_id = fields.Many2one("odone.offer.version", "Versión generada", ondelete="set null")
    email_subject = fields.Char("Asunto del correo propuesto")
    email_body = fields.Html("Cuerpo del correo propuesto", sanitize=True)
    followup_id = fields.Many2one("odone.offer.followup", "Seguimiento", ondelete="set null")
    author_id = fields.Many2one("res.users", default=lambda s: s.env.user)
    changes = fields.Text("Cambios aplicados", help="Resumen calculado por Odoo de lo que cambió en la versión.")
    focus_page = fields.Integer("Página del cambio")
    pending_ops = fields.Text("Cambios por confirmar",
                              help="Operaciones retenidas porque tocaban una página distinta a la que nombró el comercial.")
    pending_summary = fields.Char("Resumen del cambio por confirmar")
