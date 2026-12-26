"""Envío de los seguimientos de ofertas por el módulo WhatsApp de Odoo Enterprise.

Los mensajes que inicia la empresa (fuera de la ventana de 24 h de atención) solo pueden enviarse con
plantillas aprobadas por Meta. Por eso cada seguimiento usa una plantilla con variables de texto libre:
  {{1}} nombre del contacto · {{2}} comercial · {{3}} mensaje personalizado por el agente · {{4}} enlace a la propuesta
El agente llena {{3}}; el resto lo pone Odoo.
"""
import logging
import re

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# código -> (nombre visible, cuerpo con {company})
TEMPLATES_SO = {
    "odone_seguimiento_revision": (
        "Od.One · Seguimiento propuesta (revisión)",
        "Hola {{1}}, te saluda {{2}} de {company}. {{3}} Puedes consultar la propuesta aquí: {{4}} "
        "Quedo atento a tus comentarios."),
    "odone_seguimiento_reunion": (
        "Od.One · Seguimiento propuesta (reunión)",
        "Hola {{1}}, soy {{2}} de {company}. {{3}} Te comparto de nuevo la propuesta: {{4}} "
        "¿Te queda bien que agendemos un espacio?"),
    "odone_seguimiento_cierre": (
        "Od.One · Seguimiento propuesta (vigencia)",
        "Hola {{1}}, te escribe {{2}} de {company}. {{3}} La propuesta sigue disponible aquí: {{4}} "
        "Cualquier ajuste que necesites, con gusto lo revisamos."),
}
TEMPLATES_LEAD = {
    "odone_seguimiento_oportunidad": (
        "Od.One · Seguimiento oportunidad",
        "Hola {{1}}, te saluda {{2}} de {company}. {{3}} Quedo atento a tus comentarios."),
}


def _clean_param(text, limit=900):
    """Meta no admite saltos de línea, tabulaciones ni más de 4 espacios seguidos en los parámetros."""
    text = re.sub(r"\s+", " ", text or "").strip()
    return text[:limit]


class OdoneOfferFollowupWhatsapp(models.Model):
    _inherit = "odone.offer.followup"

    # ------------------------------------------------------------------ plantillas
    @api.model
    def _odone_wa_template(self, model, code):
        Template = self.env["whatsapp.template"].sudo()
        key = "template_name" if "template_name" in Template._fields else "name"
        domain = [(key, "=", code)]
        if "model" in Template._fields:
            tmpl = Template.search(domain + [("model", "=", model)], limit=1)
            if tmpl:
                return tmpl
        return Template.search(domain, limit=1)

    def _odone_wa_code(self, record):
        self.ensure_one()
        if record._name != "sale.order":
            return "odone_seguimiento_oportunidad"
        if self.instruction or self.step <= 1:
            return "odone_seguimiento_revision"
        return "odone_seguimiento_reunion" if self.step == 2 else "odone_seguimiento_cierre"

    # ------------------------------------------------------------------ envío
    def _send_whatsapp(self):
        self.ensure_one()
        offer = self.offer_id
        record = offer.sale_order_id or offer.lead_id
        if not record:
            raise UserError("La oferta no tiene cotización ni oportunidad desde donde enviar el WhatsApp.")
        code = self._odone_wa_code(record)
        tmpl = self._odone_wa_template(record._name, code)
        if not tmpl:
            raise UserError("No existe la plantilla de WhatsApp «%s». Créela en Ventas › Configuración › "
                            "Ofertas con IA › «Crear plantillas de WhatsApp» y envíela a aprobación." % code)
        if "status" in tmpl._fields and tmpl.status != "approved":
            raise UserError("La plantilla de WhatsApp «%s» aún no está aprobada por Meta (estado: %s)." % (
                code, tmpl.status))
        phone = self.partner_id.phone or getattr(self.partner_id, "mobile", False)
        if not phone:
            raise UserError("%s no tiene número de celular." % self.partner_id.name)

        url = offer.company_id.website or ""
        if record._name == "sale.order":
            url = record.get_base_url() + record.get_portal_url()
        values = {
            1: (self.partner_id.name or "").split(" ")[0],
            2: (offer.user_id.name or self.env.user.name or "").split(" ")[0],
            3: self.message,
            4: url,
        }
        Composer = self.env["whatsapp.composer"].with_context(
            active_model=record._name, active_ids=record.ids, active_id=record.id)
        composer = Composer.create({"res_model": record._name, "wa_template_id": tmpl.id})
        vals = {}
        for n, val in values.items():
            fname = "free_text_%s" % n
            if fname in composer._fields:
                vals[fname] = _clean_param(val)
        if "phone" in composer._fields:
            vals["phone"] = phone
        composer.write(vals)
        if hasattr(composer, "action_send_whatsapp_template"):
            composer.action_send_whatsapp_template()
        else:
            composer._send_whatsapp_template()
        _logger.info("Seguimiento %s enviado por WhatsApp (%s) a %s", self.id, code, phone)


class ResConfigSettingsWhatsapp(models.TransientModel):
    _inherit = "res.config.settings"

    def action_odone_create_wa_templates(self):
        """Crea las plantillas de seguimiento (en borrador) para enviarlas a aprobación de Meta."""
        Template = self.env["whatsapp.template"].sudo()
        account = self.env["whatsapp.account"].sudo().search([], limit=1)
        company = (self.env.company.name or "").rstrip(".")
        created = []
        for model, templates in (("sale.order", TEMPLATES_SO), ("crm.lead", TEMPLATES_LEAD)):
            model_rec = self.env["ir.model"]._get(model)
            for code, (name, body) in templates.items():
                key = "template_name" if "template_name" in Template._fields else "name"
                if Template.search([(key, "=", code)], limit=1):
                    continue
                vals = {"name": name, "template_name": code, "body": body.replace("{company}", company),
                        "model_id": model_rec.id}
                optional = {"lang_code": "es", "template_type": "utility", "phone_field": "phone",
                            "wa_account_id": account.id or False}
                vals.update({k: v for k, v in optional.items() if k in Template._fields and v})
                vals = {k: v for k, v in vals.items() if k in Template._fields}
                tmpl = Template.create(vals)
                demo = {"{{1}}": "Juan", "{{2}}": "David",
                        "{{3}}": "Queríamos saber cómo va la revisión de la propuesta y si tienen dudas del alcance.",
                        "{{4}}": "https://odone.com.co/my/orders/123"}
                for var_name in re.findall(r"{{\d+}}", vals["body"]):
                    var = tmpl.variable_ids.filtered(lambda v: v.name == var_name)
                    var_vals = {"field_type": "free_text", "demo_value": demo.get(var_name, "texto")}
                    if "line_type" in self.env["whatsapp.template.variable"]._fields:
                        var_vals["line_type"] = "body"
                    if var:
                        var.write(var_vals)
                    else:
                        tmpl.write({"variable_ids": [(0, 0, dict(var_vals, name=var_name))]})
                created.append(name)
        msg = ("Plantillas creadas: %s. Revíselas en WhatsApp › Plantillas y envíelas a aprobación de Meta."
               % ", ".join(created)) if created else "Las plantillas ya existían."
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"title": "WhatsApp", "message": msg, "sticky": True,
                           "type": "success" if created else "info"}}
