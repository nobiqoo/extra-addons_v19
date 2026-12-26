# -*- coding: utf-8 -*-
"""Bulk update of partners with the RUT uploaded to Documents: action and RUT folder."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..wizard.rut_partner_wizard import MIMETYPES


class DocumentsDocument(models.Model):
    _inherit = 'documents.document'

    def _rut_files(self):
        return self.filtered(lambda document: document.type == 'binary' and document.attachment_id
                             and document.mimetype in MIMETYPES.values())

    def action_rut_update_partners(self):
        """Action of Documents: update the partners with the RUT selected."""
        if not self.env.user.has_group('odone_partner_rut_ai.group_partner_rut'):
            raise UserError(_('Necesita el permiso "Crear terceros desde RUT".'))
        documents = self._rut_files()
        if not documents:
            raise UserError(_('Seleccione RUT en PDF, JPG o PNG.'))
        batch = self.env['rut.update.batch'].with_company(documents[0].company_id or self.env.company) \
            ._create_from_attachments(documents.attachment_id, documents)
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'rut.update.batch',
            'res_id': batch.id,
            'view_mode': 'form',
            'target': 'current',
        }

    @api.model_create_multi
    def create(self, vals_list):
        documents = super().create(vals_list)
        documents._rut_queue_from_folder()
        return documents

    def write(self, vals):
        moved = self.browse() if 'folder_id' not in vals else self.filtered(
            lambda document: document.folder_id.id != vals['folder_id'])
        result = super().write(vals)
        moved._rut_queue_from_folder()
        return result

    def _rut_queue_from_folder(self):
        """RUT uploaded (or moved) to the RUT folder of a company: update their partners alone."""
        companies = self.env['res.company'].sudo().search([('rut_documents_folder_id', '!=', False)])
        for company in companies:
            documents = self._rut_files().filtered(lambda document: document.folder_id == company.rut_documents_folder_id)
            if not documents:
                continue
            run_user = self.env.user if self.env.user._is_internal() and self.env.user.has_group(
                'odone_partner_rut_ai.group_partner_rut') else self.env.ref('base.user_root')
            self.env['rut.update.batch'].sudo().with_company(company)._create_from_attachments(
                documents.sudo().attachment_id, documents.sudo(), run_user=run_user)


class ResCompany(models.Model):
    _inherit = 'res.company'

    rut_documents_folder_id = fields.Many2one(
        'documents.document', 'Carpeta de RUT', domain=[('type', '=', 'folder')],
        help='Los RUT que se suban a esta carpeta de Documentos actualizan su tercero solos.')


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    rut_documents_folder_id = fields.Many2one(related='company_id.rut_documents_folder_id', readonly=False)
