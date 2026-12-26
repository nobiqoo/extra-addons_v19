# -*- coding: utf-8 -*-

from odoo import fields, models


class MailMessage(models.Model):
    _inherit = 'mail.message'

    # Los comentarios que publica la API (el asistente de odone.dev) se marcan
    # para que quien lee el chatter pueda distinguirlos de los de las personas
    # y no avisarse a sí mismo de lo que acaba de publicar.
    helpdesk_api_posted = fields.Boolean(
        string='Publicado por la API de helpdesk', readonly=True, copy=False)
