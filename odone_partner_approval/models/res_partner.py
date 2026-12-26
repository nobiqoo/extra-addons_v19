# -*- coding: utf-8 -*-
import logging

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

SCOPES = [('both', 'Ventas y compras'), ('sale', 'Ventas'), ('purchase', 'Compras')]


class ResPartner(models.Model):
    _inherit = 'res.partner'

    # Defaults are True/approved so that the partners that exist when the module is installed
    # stay usable; new partners are set "Por aprobar" in create() when the company asks for it.
    partner_approval_state = fields.Selection(
        [('to_approve', 'Por aprobar'), ('pending', 'En aprobación'), ('approved', 'Aprobado'),
         ('refused', 'Rechazado')],
        'Estado de aprobación', default='approved', copy=False, tracking=True, index=True)
    sale_approved = fields.Boolean('Habilitado para ventas', default=True, copy=False, tracking=True)
    purchase_approved = fields.Boolean('Habilitado para compras', default=True, copy=False, tracking=True)
    partner_approval_request_ids = fields.One2many(
        'approval.request', 'partner_id', 'Solicitudes de aprobación',
        domain=[('category_id.approval_type', '=', 'partner')])
    partner_approval_request_count = fields.Integer(compute='_compute_partner_approval_request_count')
    partner_approval_enabled = fields.Boolean(compute='_compute_partner_approval_enabled')
    sagrilaft_enabled = fields.Boolean(compute='_compute_partner_approval_enabled')
    sagrilaft_document_ids = fields.One2many('partner.sagrilaft.document', 'partner_id', 'Documentos SAGRILAFT')
    sagrilaft_missing = fields.Char('Documentos SAGRILAFT pendientes', compute='_compute_sagrilaft_missing')

    @api.depends_context('company')
    def _compute_partner_approval_enabled(self):
        company = self.env.company
        for partner in self:
            partner.partner_approval_enabled = company.partner_approval_enabled
            partner.sagrilaft_enabled = company.sagrilaft_enabled

    def _compute_partner_approval_request_count(self):
        for partner in self:
            partner.partner_approval_request_count = len(partner.partner_approval_request_ids)

    @api.depends('sagrilaft_document_ids.file', 'sagrilaft_document_ids.document_date', 'customer_rank',
                 'supplier_rank', 'is_company')
    @api.depends_context('company')
    def _compute_sagrilaft_missing(self):
        for partner in self:
            partner.sagrilaft_missing = ', '.join(partner._sagrilaft_pending(partner._approval_scope()))

    # ── Estado inicial ───────────────────────────────────────────────────

    @api.model_create_multi
    def create(self, vals_list):
        company = self.env.company
        if company.partner_approval_enabled and not self.env.context.get('partner_approval_skip'):
            for vals in vals_list:
                # Contacts and addresses of a company follow it: only the main partner is approved
                if not vals.get('parent_id'):
                    vals.setdefault('partner_approval_state', 'to_approve')
                    vals.setdefault('sale_approved', False)
                    vals.setdefault('purchase_approved', False)
        partners = super().create(vals_list)
        if company.partner_approval_enabled and company.partner_approval_auto_request:
            for partner in partners.filtered(lambda p: p.partner_approval_state == 'to_approve'):
                partner._auto_request_approval()
        return partners

    def _auto_request_approval(self):
        """Ask for the approval when the partner is created; if it cannot (no approvers), it stays to approve."""
        try:
            with self.env.cr.savepoint():
                self.action_request_partner_approval()
        except UserError as error:
            _logger.info('Partner %s: approval not requested automatically: %s', self.id, error)
            self.message_post(body=_('No se pudo solicitar la aprobación automáticamente: %s', error))

    # ── Habilitación ─────────────────────────────────────────────────────

    def _approval_scope(self):
        """What the partner is approved for: customers for sales, suppliers for purchases, or both."""
        self.ensure_one()
        partner = self.commercial_partner_id
        if partner.supplier_rank and not partner.customer_rank:
            return 'purchase'
        if partner.customer_rank and not partner.supplier_rank:
            return 'sale'
        return 'both'

    def _sagrilaft_pending(self, scope):
        """Names of the required SAGRILAFT documents missing or expired for ``scope``."""
        self.ensure_one()
        if not self.env.company.sagrilaft_enabled:
            return []
        partner = self.commercial_partner_id
        today = fields.Date.context_today(self)
        types = self.env['partner.sagrilaft.document.type'].search([
            ('required', '=', True), ('company_id', 'in', (self.env.company.id, False))])
        pending = []
        for doc_type in types.filtered(lambda t: t._applies(partner, scope)):
            documents = partner.sagrilaft_document_ids.filtered(lambda d: d.type_id == doc_type and d.file)
            if not documents:
                pending.append(doc_type.name)
            elif all(d.expiry_date and d.expiry_date < today for d in documents):
                pending.append(_('%s (vencido)', doc_type.name))
        return pending

    def action_sagrilaft_load_documents(self):
        """Add a line for every SAGRILAFT document the partner is asked for, to attach the files."""
        for partner in self:
            scope = partner._approval_scope()
            types = self.env['partner.sagrilaft.document.type'].search(
                [('company_id', 'in', (self.env.company.id, False))])
            existing = partner.sagrilaft_document_ids.mapped('type_id')
            partner.sagrilaft_document_ids = [
                fields.Command.create({'type_id': doc_type.id})
                for doc_type in types.filtered(lambda t: t._applies(partner, scope)) - existing]

    def action_request_partner_approval(self, scope=None):
        """Create and submit the approval request of the partner in the configured approval type."""
        for partner in self:
            partner = partner.commercial_partner_id
            company = self.env.company
            category = company.partner_approval_category_id
            if not category:
                raise UserError(_('Configure el tipo de aprobación de terceros en Ajustes › Contactos.'))
            if partner.partner_approval_request_ids.filtered(lambda r: r.request_status in ('new', 'pending')):
                raise UserError(_('%s ya tiene una solicitud de aprobación en curso.', partner.display_name))
            scope = scope or partner._approval_scope()
            pending = partner._sagrilaft_pending(scope)
            reason = Markup('<p>%s</p>') % _('Habilitar a %(partner)s para: %(scope)s.',
                                              partner=partner.display_name, scope=dict(SCOPES)[scope])
            if pending:
                reason += Markup('<p>%s</p>') % _('Documentos SAGRILAFT pendientes: %s', ', '.join(pending))
            request = self.env['approval.request'].create({
                'name': _('Aprobación de tercero: %s', partner.display_name),
                'category_id': category.id,
                'partner_id': partner.id,
                'partner_approval_scope': scope,
                'reason': reason,
                'request_owner_id': self.env.user.id,
            })
            request.action_confirm()
            partner.partner_approval_state = 'pending'
            partner.message_post(body=_('Solicitud de aprobación enviada (%(scope)s): %(request)s',
                                        scope=dict(SCOPES)[scope], request=request.name))
        return True

    def action_open_partner_approval_requests(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Aprobaciones del tercero'),
            'res_model': 'approval.request',
            'view_mode': 'list,form',
            'domain': [('id', 'in', self.commercial_partner_id.partner_approval_request_ids.ids)],
            'context': {'create': False},
        }

    def _partner_approval_result(self, request):
        """Apply the result of an approval request to the partner (called with the rights of the approver)."""
        self.ensure_one()
        self = self.sudo()
        scope = request.partner_approval_scope or 'both'
        if request.request_status == 'approved':
            values = {'partner_approval_state': 'approved'}
            if scope in ('both', 'sale'):
                values['sale_approved'] = True
            if scope in ('both', 'purchase'):
                values['purchase_approved'] = True
            self.sudo().with_context(partner_approval_skip=True).write(values)
            self.message_post(body=_('Tercero aprobado para %(scope)s (%(request)s).',
                                     scope=dict(SCOPES)[scope], request=request.name))
        elif request.request_status == 'refused':
            refusers = request.approver_ids.filtered(lambda a: a.status == 'refused').mapped('user_id.name')
            self.sudo().write({'partner_approval_state': 'refused'})
            self.message_post(body=_('Aprobación rechazada por %(users)s (%(request)s). Revise el motivo en la solicitud.',
                                     users=', '.join(refusers), request=request.name))
            if request.request_owner_id:
                self.activity_schedule(
                    'mail.mail_activity_data_todo', user_id=request.request_owner_id.id,
                    summary=_('Tercero rechazado: revisar y volver a solicitar'))

    def _check_partner_approved(self, scope, document=''):
        """Raise if the partner cannot be used for ``scope`` ('sale' or 'purchase')."""
        if not self.env.company.partner_approval_enabled:
            return
        for partner in self.commercial_partner_id:
            approved = partner.sale_approved if scope == 'sale' else partner.purchase_approved
            if not approved:
                raise UserError(_(
                    'El tercero %(partner)s no está aprobado para %(scope)s (estado: %(state)s), así que no se '
                    'puede confirmar %(document)s. Solicite la aprobación desde el contacto.',
                    partner=partner.display_name, scope=dict(SCOPES)[scope].lower(),
                    state=dict(self._fields['partner_approval_state']._description_selection(self.env)).get(
                        partner.partner_approval_state), document=document or _('el documento')))
