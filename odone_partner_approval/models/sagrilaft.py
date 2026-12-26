# -*- coding: utf-8 -*-
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class PartnerSagrilaftDocumentType(models.Model):
    _name = 'partner.sagrilaft.document.type'
    _description = 'Documento SAGRILAFT requerido'
    _order = 'sequence, id'

    name = fields.Char('Documento', required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    company_id = fields.Many2one('res.company', 'Compañía', help='Vacío: para todas las compañías.')
    applies_to = fields.Selection(
        [('both', 'Clientes y proveedores'), ('customer', 'Clientes'), ('supplier', 'Proveedores')],
        'Aplica a', required=True, default='both')
    person_type = fields.Selection(
        [('all', 'Natural o jurídica'), ('person', 'Persona natural'), ('company', 'Persona jurídica')],
        'Tipo de persona', required=True, default='all')
    required = fields.Boolean('Obligatorio para aprobar', default=True)
    validity_days = fields.Integer(
        'Vigencia (días)', help='Días desde la fecha del documento en que deja de ser válido. 0: no vence.')
    description = fields.Text('Qué se pide')
    attachment_description = fields.Char(
        'Tomar del adjunto', help='Si al tercero se le adjunta un archivo con esta descripción (por ejemplo "RUT" o '
                                  '"Certificado bancario", como los deja el asistente de RUT), se toma como este documento.')

    def _applies(self, partner, scope):
        """Whether the document is asked to ``partner`` for ``scope`` ('sale', 'purchase' or 'both')."""
        self.ensure_one()
        person = 'company' if partner.is_company else 'person'
        if self.person_type not in ('all', person):
            return False
        if self.applies_to == 'both':
            return True
        wanted = {'sale': {'customer'}, 'purchase': {'supplier'}, 'both': {'customer', 'supplier'}}[scope]
        return self.applies_to in wanted


class PartnerSagrilaftDocument(models.Model):
    _name = 'partner.sagrilaft.document'
    _description = 'Documento SAGRILAFT del tercero'
    _order = 'sequence, id'

    partner_id = fields.Many2one('res.partner', 'Tercero', required=True, ondelete='cascade', index=True)
    type_id = fields.Many2one('partner.sagrilaft.document.type', 'Documento', required=True, ondelete='restrict')
    sequence = fields.Integer(related='type_id.sequence', store=True)
    required = fields.Boolean(related='type_id.required')
    file = fields.Binary('Archivo', attachment=True)
    file_name = fields.Char('Nombre del archivo')
    document_date = fields.Date('Fecha del documento')
    expiry_date = fields.Date('Vence', compute='_compute_state', store=True)
    state = fields.Selection(
        [('missing', 'Falta'), ('valid', 'Vigente'), ('expired', 'Vencido')],
        'Estado', compute='_compute_state', store=True)
    uploaded_by_id = fields.Many2one('res.users', 'Cargado por', readonly=True)
    uploaded_on = fields.Datetime('Cargado el', readonly=True)
    note = fields.Char('Observación')

    @api.depends('file', 'document_date', 'type_id.validity_days')
    def _compute_state(self):
        today = fields.Date.context_today(self)
        for document in self:
            days = document.type_id.validity_days
            start = document.document_date or (document.uploaded_on and document.uploaded_on.date())
            document.expiry_date = start + relativedelta(days=days) if days and start else False
            if not document.file:
                document.state = 'missing'
            elif document.expiry_date and document.expiry_date < today:
                document.state = 'expired'
            else:
                document.state = 'valid'

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('file'):
                vals.update(uploaded_by_id=self.env.uid, uploaded_on=fields.Datetime.now())
        return super().create(vals_list)

    def write(self, vals):
        if 'file' in vals:
            vals = dict(vals, uploaded_by_id=self.env.uid if vals['file'] else False,
                        uploaded_on=fields.Datetime.now() if vals['file'] else False)
        return super().write(vals)

    @api.model
    def _cron_refresh_expiry(self):
        """Documents whose term ended today become expired."""
        self.search([('state', '=', 'valid'), ('expiry_date', '<', fields.Date.context_today(self))])._compute_state()


class IrAttachment(models.Model):
    _inherit = 'ir.attachment'

    @api.model_create_multi
    def create(self, vals_list):
        attachments = super().create(vals_list)
        if self.env.company.sagrilaft_enabled:
            attachments._sagrilaft_from_attachment()
        return attachments

    def _sagrilaft_from_attachment(self):
        """The RUT and the bank certificate attached to the partner fill their SAGRILAFT document."""
        partner_attachments = self.filtered(lambda a: a.res_model == 'res.partner' and a.res_id and a.description)
        if not partner_attachments:
            return
        types = self.env['partner.sagrilaft.document.type'].sudo().search([
            ('attachment_description', '!=', False), ('company_id', 'in', (self.env.company.id, False))])
        for attachment in partner_attachments:
            doc_type = types.filtered(lambda t: t.attachment_description.strip().lower() == attachment.description.strip().lower())[:1]
            if not doc_type:
                continue
            partner = self.env['res.partner'].sudo().browse(attachment.res_id).commercial_partner_id
            document_date = fields.Date.context_today(self)
            if 'rut_date' in partner._fields and doc_type.attachment_description.strip().lower() == 'rut' and partner.rut_date:
                document_date = partner.rut_date
            values = {'file': attachment.datas, 'file_name': attachment.name, 'document_date': document_date,
                      'note': _('Tomado del adjunto %s', attachment.name)}
            document = partner.sagrilaft_document_ids.filtered(lambda d: d.type_id == doc_type)[:1]
            if document:
                document.write(values)
            else:
                self.env['partner.sagrilaft.document'].sudo().create(dict(values, partner_id=partner.id, type_id=doc_type.id))
