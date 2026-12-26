# -*- coding: utf-8 -*-
from odoo import fields, models


class OdoneFsAiPreview(models.TransientModel):
    _name = 'odone.fs.ai.preview'
    _description = "Vista previa del prompt de IA"

    report_note_id = fields.Many2one('odone.fs.report.note', string="Nota", readonly=True)
    system_prompt = fields.Text(string="Instrucciones del sistema", readonly=True)
    user_prompt = fields.Text(string="Datos de la nota", readonly=True)
