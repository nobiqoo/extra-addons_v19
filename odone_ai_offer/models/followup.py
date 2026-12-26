"""Seguimientos al cliente después de enviar la oferta (WhatsApp / correo).

Flujo:
  1. Al «Agregar a la oferta» (o cuando el comercial se lo pide al agente) se programan los seguimientos
     según la cadencia configurada (por defecto días 3, 7 y 14; nunca más allá del máximo de días).
  2. Un cron revisa los seguimientos vencidos dentro del horario hábil. Antes de escribir verifica si el
     cliente ya respondió, si la cotización se confirmó o si la oportunidad se ganó o se perdió: en ese caso
     no escribe y cancela los seguimientos restantes.
  3. El agente redacta el mensaje personalizado. Según la configuración (comercial / oferta) se envía solo
     o queda pendiente de aprobación con una actividad para el comercial (se envía con un clic).
  4. Si el cliente responde, se cancelan los seguimientos, se resume la respuesta y se avisa al comercial.
"""
import logging
from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

from ..lib import ai_client

_logger = logging.getLogger(__name__)

DRAFT_PROMPT = """Eres el agente comercial de %(company)s. Redacta UN mensaje corto de seguimiento por %(channel)s
para el cliente sobre la propuesta comercial que se le envió. Es el seguimiento número %(step)s de %(total)s
(%(days)s días desde el envío). Objetivo de este seguimiento: %(goal)s
Reglas: español de Colombia, cordial y profesional, máximo 220 caracteres, sin saltos de línea, sin emojis,
sin saludo ni despedida (la plantilla ya saluda con el nombre y se despide), no inventes datos, menciona algo
concreto del negocio si el historial lo permite. No ofrezcas descuentos salvo que el comercial lo haya indicado.
Responde solo JSON: {"mensaje": "..."}"""

REPLY_PROMPT = """Eres el agente comercial de %(company)s. El cliente respondió al seguimiento de la propuesta.
Analiza la respuesta y devuelve solo JSON:
{"resumen": "una o dos frases para el comercial", "intencion": "interesado|revisando|objecion|no_interesado|otro",
 "probabilidad_sugerida": 0-100 o null, "reprogramar_dias": número de días para volver a escribir si el cliente
 pidió tiempo (por ejemplo "la otra semana" = 7), o null, "siguiente_paso": "acción recomendada al comercial"}"""

GOALS = {
    1: "preguntar cómo va la revisión de la propuesta y si tienen dudas.",
    2: "ofrecer una reunión corta para resolver dudas del alcance o de la inversión.",
    3: "último recordatorio amable antes de que venza la vigencia de la oferta; preguntar si siguen interesados.",
}


class OdoneOfferFollowup(models.Model):
    _name = "odone.offer.followup"
    _description = "Seguimiento al cliente de la oferta"
    _order = "scheduled_date, id"

    offer_id = fields.Many2one("odone.offer", required=True, ondelete="cascade", index=True)
    step = fields.Integer("Seguimiento #", default=1)
    total_steps = fields.Integer(default=1)
    days_after = fields.Integer("Días desde el envío")
    scheduled_date = fields.Datetime("Programado para", required=True, index=True)
    channel = fields.Selection([("whatsapp", "WhatsApp"), ("email", "Correo")], default="whatsapp", required=True)
    partner_id = fields.Many2one("res.partner", "Destinatario", required=True)
    user_id = fields.Many2one(related="offer_id.user_id", store=True, string="Comercial")
    state = fields.Selection([
        ("scheduled", "Programado"), ("pending", "Pendiente de aprobación"), ("sent", "Enviado"),
        ("cancelled", "Cancelado"), ("failed", "Error"),
    ], default="scheduled", required=True, index=True)
    message = fields.Text("Mensaje")
    instruction = fields.Char("Indicación del comercial", help="Lo que el comercial pidió decir en este seguimiento.")
    reason = fields.Char("Detalle")
    sent_date = fields.Datetime("Enviado el")
    activity_id = fields.Many2one("mail.activity", ondelete="set null")

    # ------------------------------------------------------------------ configuración
    @api.model
    def _param(self, key, default):
        return self.env["ir.config_parameter"].sudo().get_param("odone_ai_offer.%s" % key, default)

    @api.model
    def _cadence(self):
        max_days = int(self._param("followup_max_days", "14") or 14)
        days = []
        for part in (self._param("followup_days", "3,7,14") or "").split(","):
            part = part.strip()
            if part.isdigit() and 0 < int(part) <= max_days:
                days.append(int(part))
        return sorted(set(days)) or [min(3, max_days)]

    @api.model
    def _hours(self):
        return (float(self._param("followup_hour_from", "8") or 8), float(self._param("followup_hour_to", "18") or 18))

    def _tz(self):
        tz = self.user_id.tz or self.env.user.tz or self.offer_id.company_id.partner_id.tz or "America/Bogota"
        return pytz.timezone(tz)

    def _in_business_hours(self, now_utc=None):
        self.ensure_one()
        now_utc = now_utc or fields.Datetime.now()
        local = pytz.utc.localize(now_utc).astimezone(self._tz())
        h_from, h_to = self._hours()
        hour = local.hour + local.minute / 60.0
        return local.weekday() < 5 and h_from <= hour < h_to

    @api.model
    def _business_slot(self, offer, days):
        """Fecha/hora UTC a `days` días, movida al siguiente momento hábil (10:00 a.m. local por defecto)."""
        user = offer.user_id or self.env.user
        tz = pytz.timezone(user.tz or offer.company_id.partner_id.tz or "America/Bogota")
        h_from, h_to = self._hours()
        target_hour = min(max(10.0, h_from), h_to - 1)
        local_today = pytz.utc.localize(fields.Datetime.now()).astimezone(tz).date()
        day = local_today + timedelta(days=days)
        while day.weekday() >= 5:
            day += timedelta(days=1)
        local_dt = tz.localize(datetime.combine(day, time(int(target_hour), int((target_hour % 1) * 60))))
        return local_dt.astimezone(pytz.utc).replace(tzinfo=None)

    # ------------------------------------------------------------------ condiciones de parada
    def _stop_reason(self):
        """Devuelve el motivo para NO escribir (o False)."""
        self.ensure_one()
        offer = self.offer_id
        order, lead = offer.sale_order_id, offer.lead_id
        if order and order.state == "sale":
            return "la cotización %s ya fue confirmada" % order.name
        if order and order.state == "cancel":
            return "la cotización %s fue cancelada" % order.name
        if lead:
            if not lead.active:
                return "la oportunidad está archivada / perdida"
            if lead.stage_id.is_won:
                return "la oportunidad está ganada"
        reply = self._client_replies()
        if reply:
            return "el cliente ya respondió"
        return False

    def _client_partners(self):
        partner = self.partner_id
        commercial = partner.commercial_partner_id
        return commercial | commercial.child_ids | partner

    def _since(self):
        """Desde cuándo buscar respuestas: último seguimiento enviado o envío de la oferta."""
        self.ensure_one()
        offer = self.offer_id
        dates = offer.followup_ids.filtered(lambda f: f.state == "sent" and f.sent_date).mapped("sent_date")
        if offer.followup_last_reply:
            dates.append(offer.followup_last_reply)
        return max(dates) if dates else (offer.followup_start or self.create_date)

    def _client_replies(self, since=None):
        """Mensajes del cliente (correo, WhatsApp, portal) posteriores al último contacto."""
        self.ensure_one()
        since = since or self._since()
        partners = self._client_partners()
        offer = self.offer_id
        domain = [("author_id", "in", partners.ids), ("date", ">=", since),
                  ("message_type", "in", ("email", "comment", "whatsapp_message"))]
        targets = []
        if offer.sale_order_id:
            targets.append(("sale.order", offer.sale_order_id.id))
        if offer.lead_id:
            targets.append(("crm.lead", offer.lead_id.id))
        msgs = self.env["mail.message"].sudo().search(domain + [("model", "in", ("sale.order", "crm.lead", "discuss.channel"))],
                                                      order="date desc", limit=20)
        result = self.env["mail.message"]
        for m in msgs:
            if (m.model, m.res_id) in targets:
                result |= m
            elif m.model == "discuss.channel":
                channel = self.env["discuss.channel"].sudo().browse(m.res_id)
                if channel.channel_type in ("whatsapp", "chat"):
                    result |= m
        return result

    # ------------------------------------------------------------------ redacción
    def _fallback_text(self):
        self.ensure_one()
        offer = self.offer_id
        ref = offer.sale_order_id.name or offer.name
        if self.step == 1:
            return "Quería saber cómo va la revisión de la propuesta %s y si tienen alguna duda que podamos resolver." % ref
        if self.step == 2:
            return ("Si les sirve, podemos agendar una reunión corta esta semana para revisar el alcance y la "
                    "inversión de la propuesta %s." % ref)
        return ("Antes de que venza la vigencia de la propuesta %s, quería confirmar si siguen interesados o si "
                "podemos ajustar algo." % ref)

    def _draft(self):
        """El agente redacta el texto personalizado; si la IA no está disponible, usa un texto base."""
        for fu in self:
            text = ""
            if fu.offer_id._ai_configured():
                offer = fu.offer_id
                system = DRAFT_PROMPT % {
                    "company": offer.company_id.name, "channel": dict(fu._fields["channel"].selection)[fu.channel],
                    "step": fu.step, "total": fu.total_steps, "days": fu.days_after,
                    "goal": fu.instruction or GOALS.get(min(fu.step, 3)),
                }
                ctx = "%s\n\n## CRM\n%s" % (offer._context_text(), offer._crm_context())
                version = offer.current_version_id
                if version:
                    ctx += "\n\nOferta %s: subtotal %s, %s" % (
                        version.name, "{:,.0f}".format(version.amount_untaxed).replace(",", "."),
                        version.get_content()["meta"].get("subtitulo") or "")
                try:
                    data = ai_client.parse_json(ai_client.call_ai(
                        self.env, system, [{"type": "text", "text": ctx}], max_tokens=600))
                    text = (data.get("mensaje") or "").strip()
                except ai_client.AIError as e:
                    _logger.warning("Seguimiento %s: IA no disponible (%s); se usa texto base", fu.id, e)
            text = " ".join((text or fu._fallback_text()).split())[:400]
            fu.message = text
        return True

    # ------------------------------------------------------------------ envío
    def _auto_send(self):
        self.ensure_one()
        mode = self.offer_id.followup_mode
        if mode == "user":
            return bool(self.offer_id.user_id.odone_followup_auto_send)
        return mode == "auto"

    def _request_approval(self):
        for fu in self:
            fu.state = "pending"
            user = fu.offer_id.user_id or self.env.user
            act = fu.offer_id.activity_schedule(
                "mail.mail_activity_data_todo", date_deadline=fields.Date.context_today(fu),
                summary="Aprobar seguimiento %s a %s" % (
                    dict(fu._fields["channel"].selection)[fu.channel], fu.partner_id.name),
                note="<p>Mensaje propuesto por el agente:</p><blockquote>%s</blockquote>"
                     "<p>Apruébelo en la oferta (pestaña Seguimientos o en el estudio).</p>" % fu.message,
                user_id=user.id)
            fu.activity_id = act
            fu.offer_id._log_chat("assistant", "📲 Seguimiento #%s listo para %s (%s):\n«%s»\nApruébalo para enviarlo." % (
                fu.step, fu.partner_id.name, dict(fu._fields["channel"].selection)[fu.channel], fu.message),
                followup=fu)

    def action_approve_send(self):
        for fu in self:
            if fu.state not in ("pending", "scheduled", "failed"):
                raise UserError("El seguimiento ya fue %s." % dict(fu._fields["state"].selection)[fu.state].lower())
            if not fu.message:
                fu._draft()
            fu._send()
        return True

    def action_cancel(self):
        for fu in self.filtered(lambda f: f.state in ("scheduled", "pending", "failed")):
            fu.state = "cancelled"
            fu.reason = fu.reason or "Cancelado por el comercial"
            if fu.activity_id:
                fu.activity_id.unlink()
        return True

    def action_redraft(self):
        self._draft()
        return True

    def _send(self):
        for fu in self:
            try:
                if fu.channel == "whatsapp":
                    fu._send_whatsapp()
                else:
                    fu._send_email()
            except (UserError, ValueError) as e:
                fu.write({"state": "failed", "reason": str(e)[:250]})
                fu.offer_id._log_chat("error", "No pude enviar el seguimiento #%s: %s" % (fu.step, e))
                continue
            fu.write({"state": "sent", "sent_date": fields.Datetime.now()})
            if fu.activity_id:
                fu.activity_id.action_feedback(feedback="Seguimiento enviado")
            fu.offer_id._log_chat("assistant", "✅ Seguimiento #%s enviado a %s por %s." % (
                fu.step, fu.partner_id.name, dict(fu._fields["channel"].selection)[fu.channel]), followup=fu)

    def _send_whatsapp(self):
        """Implementado en models/whatsapp.py (WhatsApp de Odoo Enterprise)."""
        raise NotImplementedError()

    def _send_email(self):
        self.ensure_one()
        if not self.partner_id.email:
            raise UserError("%s no tiene correo electrónico." % self.partner_id.name)
        record = self.offer_id.sale_order_id or self.offer_id.lead_id or self.offer_id
        first = (self.partner_id.name or "").split(" ")[0]
        body = "<p>Hola %s,</p><p>%s</p><p>Quedo atento a tus comentarios.</p><p>%s<br/>%s</p>" % (
            first, self.message, self.offer_id.user_id.name or "", self.offer_id.company_id.name)
        record.message_post(body=body, subject="Seguimiento propuesta %s" % (
            self.offer_id.sale_order_id.name or self.offer_id.name),
            partner_ids=self.partner_id.ids, message_type="comment", subtype_xmlid="mail.mt_comment")

    # ------------------------------------------------------------------ cron
    @api.model
    def _cron_process(self, limit=50):
        now = fields.Datetime.now()
        # 1) respuestas del cliente a seguimientos ya enviados
        offers = self.search([("state", "=", "sent"), ("sent_date", ">=", now - timedelta(days=30))]).offer_id
        for offer in offers:
            offer._check_client_reply()
        # 2) seguimientos vencidos
        due = self.search([("state", "=", "scheduled"), ("scheduled_date", "<=", now)], limit=limit)
        for fu in due:
            if fu.state != "scheduled" or not fu._in_business_hours(now):
                continue
            reason = fu._stop_reason()
            if reason:
                fu.offer_id._cancel_followups("No se escribe al cliente: %s." % reason)
                continue
            fu._draft()
            if fu._auto_send():
                fu._send()
            else:
                fu._request_approval()
        return True


class OdoneOfferFollowupMixin(models.Model):
    _inherit = "odone.offer"

    followup_ids = fields.One2many("odone.offer.followup", "offer_id", "Seguimientos")
    followup_enabled = fields.Boolean("Seguimientos automáticos", default=True,
                                      help="Al agregar la oferta a la cotización se programan los seguimientos al cliente.")
    followup_mode = fields.Selection([
        ("user", "Según el comercial"), ("approve", "Con aprobación"), ("auto", "Envío automático")],
        string="Envío de seguimientos", default="user", required=True)
    followup_channel = fields.Selection([("whatsapp", "WhatsApp"), ("email", "Correo")], string="Canal",
                                        default=lambda s: s.env["ir.config_parameter"].sudo().get_param(
                                            "odone_ai_offer.followup_channel", "whatsapp"))
    followup_partner_id = fields.Many2one("res.partner", "Contacto para seguimiento",
                                          help="Por defecto el contacto de la oportunidad o de la cotización.")
    followup_start = fields.Datetime("Inicio de seguimientos", copy=False)
    followup_last_reply = fields.Datetime("Última respuesta atendida", copy=False)
    followup_pending_count = fields.Integer(compute="_compute_followup_pending_count")

    def _compute_followup_pending_count(self):
        for rec in self:
            rec.followup_pending_count = len(rec.followup_ids.filtered(lambda f: f.state in ("scheduled", "pending")))

    def _ai_configured(self):
        return bool(self.env["ir.config_parameter"].sudo().get_param("odone_ai_offer.api_key"))

    def _followup_partner(self):
        self.ensure_one()
        return (self.followup_partner_id or self.lead_id.partner_id or self.sale_order_id.partner_id
                or self.partner_id)

    def _cancel_followups(self, reason):
        for offer in self:
            todo = offer.followup_ids.filtered(lambda f: f.state in ("scheduled", "pending"))
            if not todo:
                continue
            for fu in todo:
                if fu.activity_id:
                    fu.activity_id.unlink()
            todo.write({"state": "cancelled", "reason": reason[:250]})
            offer._log_chat("assistant", "⏹️ %s Cancelé %s seguimiento(s) pendiente(s)." % (reason, len(todo)))

    def _schedule_followups(self, restart=True):
        """Programa la cadencia completa desde hoy."""
        Followup = self.env["odone.offer.followup"]
        for offer in self:
            if restart:
                offer.followup_ids.filtered(lambda f: f.state in ("scheduled", "pending")).action_cancel()
            days = Followup._cadence()
            partner = offer._followup_partner()
            offer.followup_start = fields.Datetime.now()
            for i, d in enumerate(days, 1):
                Followup.create({
                    "offer_id": offer.id, "step": i, "total_steps": len(days), "days_after": d,
                    "scheduled_date": Followup._business_slot(offer, d), "channel": offer.followup_channel or "whatsapp",
                    "partner_id": partner.id,
                })
        return True

    def schedule_single_followup(self, days, instruction=""):
        self.ensure_one()
        Followup = self.env["odone.offer.followup"]
        max_days = int(Followup._param("followup_max_days", "14") or 14)
        days = max(1, min(int(days or 1), max_days))
        if not self.followup_start:
            self.followup_start = fields.Datetime.now()
        return Followup.create({
            "offer_id": self.id, "step": len(self.followup_ids) + 1, "total_steps": len(self.followup_ids) + 1,
            "days_after": days, "scheduled_date": Followup._business_slot(self, days),
            "channel": self.followup_channel or "whatsapp", "partner_id": self._followup_partner().id,
            "instruction": (instruction or "")[:250],
        })

    def _check_client_reply(self):
        """Si el cliente respondió después del último seguimiento: cancela, resume y avisa al comercial."""
        for offer in self:
            sent = offer.followup_ids.filtered(lambda f: f.state == "sent")
            if not sent:
                continue
            last = sent.sorted("sent_date")[-1]
            since = max(last.sent_date, offer.followup_last_reply) if offer.followup_last_reply else last.sent_date
            replies = last._client_replies(since=since)
            if not replies:
                continue
            # las respuestas ya atendidas no vuelven a disparar nada (ni cancelan seguimientos reprogramados)
            offer.followup_last_reply = max(replies.mapped("date")) + timedelta(seconds=1)
            text = "\n".join(html2plaintext(m.body or "").strip() for m in replies.sorted("date"))[:2000]
            analysis = {}
            if offer._ai_configured():
                try:
                    analysis = ai_client.parse_json(ai_client.call_ai(
                        self.env, REPLY_PROMPT % {"company": offer.company_id.name},
                        [{"type": "text", "text": "Contexto:\n%s\n\nRespuesta del cliente:\n%s" % (
                            offer._context_text(), text)}], max_tokens=600))
                except ai_client.AIError as e:
                    _logger.warning("Análisis de respuesta: %s", e)
            offer._cancel_followups("El cliente respondió.")
            summary = analysis.get("resumen") or text[:300]
            note = "💬 %s respondió: «%s»" % (last.partner_id.name, text[:300])
            if analysis:
                note += "\nResumen: %s\nSiguiente paso sugerido: %s" % (summary, analysis.get("siguiente_paso") or "-")
            offer._log_chat("assistant", note)
            user = offer.user_id or self.env.user
            target = offer.lead_id or offer.sale_order_id or offer
            target.activity_schedule("mail.mail_activity_data_todo", date_deadline=fields.Date.context_today(offer),
                                     summary="El cliente respondió la propuesta", note=note.replace("\n", "<br/>"),
                                     user_id=user.id)
            prob = analysis.get("probabilidad_sugerida")
            if prob is not None and offer.lead_id:
                try:
                    offer.lead_id.probability = max(0.0, min(100.0, float(prob)))
                except (TypeError, ValueError):
                    pass
            if analysis.get("reprogramar_dias"):
                try:
                    fu = offer.schedule_single_followup(int(analysis["reprogramar_dias"]),
                                                        "El cliente pidió tiempo: retomar la conversación.")
                    offer._log_chat("assistant", "🗓️ Reprogramé un seguimiento para dentro de %s días." % fu.days_after)
                except (TypeError, ValueError):
                    pass
        return True


class ResUsers(models.Model):
    _inherit = "res.users"

    odone_followup_auto_send = fields.Boolean(
        "Seguimientos de ofertas sin aprobación",
        help="Si está activo, los seguimientos de las ofertas de este comercial se envían solos "
             "(cuando la oferta está en «Según el comercial»).")

