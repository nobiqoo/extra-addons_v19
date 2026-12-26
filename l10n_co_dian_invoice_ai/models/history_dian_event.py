# -*- coding: utf-8 -*-
from odoo import fields, models


class HistoryDianEvent(models.Model):
    _inherit = 'history.dian.event'

    document_id = fields.Many2one('dian.document', 'Documento DIAN')
