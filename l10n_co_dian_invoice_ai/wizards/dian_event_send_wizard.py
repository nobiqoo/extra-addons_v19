# -*- coding: utf-8 -*-
from odoo import api, fields, models


class DianEventSendWizard(models.TransientModel):
    _inherit = 'dian.event.send.wizard'

    document_ids = fields.Many2many('dian.document', string='Documentos DIAN')

    def _get_active_records(self):
        return super()._get_active_records() or self.document_ids

    def _get_error_records(self):
        if self.document_ids or self.error_line_ids.filtered('document_id'):
            return self.error_line_ids.mapped('document_id')
        return super()._get_error_records()

    @api.onchange('document_ids')
    def _onchange_document_ids(self):
        self._onchange_message()


class DianEventSendError(models.TransientModel):
    _inherit = 'dian.event.send.error'

    document_id = fields.Many2one('dian.document', 'Documento DIAN')
