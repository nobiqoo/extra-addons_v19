from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    odone_ai_provider = fields.Selection(
        [("anthropic", "Claude (Anthropic)"), ("openai", "OpenAI"), ("gemini", "Gemini (Google)")],
        string="Proveedor de IA", default="anthropic", config_parameter="odone_ai_offer.provider")
    odone_ai_api_key = fields.Char("API key", config_parameter="odone_ai_offer.api_key")
    odone_ai_model = fields.Char(
        "Modelo", config_parameter="odone_ai_offer.model",
        help="Vacío = modelo por defecto del proveedor (claude-sonnet-5-5, gpt-5, gemini-2.5-pro).")
    odone_ai_max_tokens = fields.Integer("Máx. tokens de respuesta", default=32000,
                                         config_parameter="odone_ai_offer.max_tokens")
    odone_ai_iva_rate = fields.Float("IVA de las ofertas (%)", default=19.0,
                                     config_parameter="odone_ai_offer.iva_rate")
    odone_ai_hourly_rate = fields.Float("Tarifa hora (COP sin IVA)", default=166000.0,
                                        config_parameter="odone_ai_offer.hourly_rate")

    odone_followup_days = fields.Char("Cadencia de seguimientos (días)", default="3,7,14",
                                      config_parameter="odone_ai_offer.followup_days",
                                      help="Días después de enviar la oferta, separados por coma.")
    odone_followup_max_days = fields.Integer("Máximo de días de seguimiento", default=14,
                                             config_parameter="odone_ai_offer.followup_max_days")
    odone_followup_hour_from = fields.Float("Horario desde", default=8.0, config_parameter="odone_ai_offer.followup_hour_from")
    odone_followup_hour_to = fields.Float("Horario hasta", default=18.0, config_parameter="odone_ai_offer.followup_hour_to")
    odone_followup_channel = fields.Selection([("whatsapp", "WhatsApp"), ("email", "Correo")], default="whatsapp",
                                              string="Canal de seguimiento", config_parameter="odone_ai_offer.followup_channel")

    odone_voice_provider = fields.Selection(
        [("browser", "Voz del navegador (Chrome o Edge)"), ("openai", "OpenAI"), ("gemini", "Gemini (Google)")],
        string="Voz del agente", default="browser", config_parameter="odone_ai_offer.voice_provider",
        help="Con OpenAI o Gemini el dictado se transcribe en el servidor (funciona en cualquier navegador) y las "
             "respuestas se leen con voz natural.")
    odone_voice_api_key = fields.Char(
        "API key de voz", config_parameter="odone_ai_offer.voice_api_key",
        help="Vacío = la misma API key del agente, si el proveedor es el mismo.")
    odone_voice_stt_model = fields.Char("Modelo de transcripción", config_parameter="odone_ai_offer.voice_stt_model",
                                        help="Vacío = gpt-4o-transcribe (OpenAI) o gemini-2.5-flash.")
    odone_voice_tts = fields.Boolean("Respuestas con voz natural", default=True,
                                     config_parameter="odone_ai_offer.voice_tts")
    odone_voice_name = fields.Char("Voz", config_parameter="odone_ai_offer.voice_name",
                                   help="Vacío = coral (OpenAI) o Kore (Gemini).")
