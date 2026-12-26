# -*- coding: utf-8 -*-
"""
Bulk update of existing partners with their RUT, loaded from Documents.

Each RUT is read with the assistant of odone_partner_rut_ai (same parser, AI and
validations) and updates the partner with its NIT: contact and identification data are
applied with the previous value in the chatter; tax data, what the AI read over an
existing value and what does not pass the validations stay to be reviewed.
"""
import base64
import json
import logging

from markupsafe import Markup

from odoo import _, api, fields, models, modules
from odoo.exceptions import UserError

from ..utils import rut_parser
# Importing the assistant defines it before RutPartnerWizard below inherits it
from ..wizard.rut_partner_wizard import MIMETYPES

_logger = logging.getLogger(__name__)

# They decide the taxes of the invoices: always reviewed by a person
TAX_FIELDS = ('fiscal_position_id', 'obligation_ids', 'fiscal_regimen', 'tax_scheme_id')
# Identity of the partner: changed only after review when it already has a value
IDENTITY_FIELDS = ('company_type', 'id_type_id', 'vat')
BATCH_SIZE = 20


class RutUpdateBatch(models.Model):
    _name = 'rut.update.batch'
    _description = 'Lote de actualización de terceros con RUT'
    _order = 'id desc'
    _check_company_auto = True

    name = fields.Char('Lote', required=True, default=lambda self: _('Nuevo'))
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company)
    user_id = fields.Many2one('res.users', 'Usuario', required=True, default=lambda self: self.env.user,
                              help='Los terceros se actualizan con los permisos de este usuario.')
    line_ids = fields.One2many('rut.update.line', 'batch_id', 'RUT')
    state = fields.Selection([('processing', 'En proceso'), ('done', 'Terminado')], 'Estado',
                             compute='_compute_counts', store=True)
    count_total = fields.Integer('RUT', compute='_compute_counts', store=True)
    count_pending = fields.Integer('Pendientes', compute='_compute_counts', store=True)
    count_done = fields.Integer('Actualizados', compute='_compute_counts', store=True)
    count_review = fields.Integer('Por revisar', compute='_compute_counts', store=True)
    count_no_changes = fields.Integer('Sin cambios', compute='_compute_counts', store=True)
    count_not_found = fields.Integer('No encontrados', compute='_compute_counts', store=True)
    count_error = fields.Integer('Con error', compute='_compute_counts', store=True)

    @api.depends('line_ids.state')
    def _compute_counts(self):
        for batch in self:
            states = batch.line_ids.mapped('state')
            batch.count_total = len(states)
            batch.count_pending = states.count('pending')
            batch.count_done = states.count('done') + states.count('reviewed')
            batch.count_review = states.count('review')
            batch.count_no_changes = states.count('no_changes')
            batch.count_not_found = states.count('not_found')
            batch.count_error = states.count('error')
            batch.state = 'processing' if batch.count_pending else 'done'

    @api.model
    def _create_from_attachments(self, attachments, documents=None, run_user=None):
        """One batch with a line per RUT file; the cron processes it."""
        documents = documents or self.env['documents.document']
        by_attachment = {document.attachment_id.id: document for document in documents}
        batch = self.create({
            'name': _('RUT %(date)s', date=fields.Datetime.to_string(fields.Datetime.context_timestamp(
                self, fields.Datetime.now()))[:16]),
            'user_id': (run_user or self.env.user).id,
            'line_ids': [fields.Command.create({
                'name': attachment.name,
                'attachment_id': attachment.id,
                'document_id': by_attachment.get(attachment.id, documents.browse()).id,
            }) for attachment in attachments],
        })
        self.env.ref('odone_partner_rut_ai.ir_cron_rut_update')._trigger()
        return batch

    def action_process_now(self):
        """Process the pending RUT now (up to one round of the cron), without waiting."""
        self.line_ids.filtered(lambda line: line.state == 'pending')[:BATCH_SIZE]._process()
        return True

    def action_open_lines(self):
        self.ensure_one()
        state = self.env.context.get('rut_line_state')
        return {
            'type': 'ir.actions.act_window',
            'name': self.name,
            'res_model': 'rut.update.line',
            'view_mode': 'list,form',
            'domain': [('batch_id', '=', self.id)] + ([('state', 'in', state.split(','))] if state else []),
        }

    @api.model
    def _cron_process(self, limit=BATCH_SIZE):
        lines = self.env['rut.update.line'].search([('state', '=', 'pending')], order='id', limit=limit)
        lines._process()
        if self.env['rut.update.line'].search_count([('state', '=', 'pending')], limit=1):
            self.env.ref('odone_partner_rut_ai.ir_cron_rut_update')._trigger()


class RutUpdateLine(models.Model):
    _name = 'rut.update.line'
    _description = 'RUT de un lote de actualización de terceros'
    _order = 'id'
    _check_company_auto = True

    batch_id = fields.Many2one('rut.update.batch', 'Lote', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='batch_id.company_id', store=True)
    name = fields.Char('Archivo', required=True)
    attachment_id = fields.Many2one('ir.attachment', 'RUT', required=True, ondelete='cascade')
    document_id = fields.Many2one('documents.document', 'Documento', ondelete='set null')
    state = fields.Selection([
        ('pending', 'Pendiente'),
        ('done', 'Actualizado'),
        ('review', 'Por revisar'),
        ('reviewed', 'Revisado'),
        ('no_changes', 'Sin cambios'),
        ('not_found', 'Tercero no encontrado'),
        ('error', 'Error'),
    ], 'Estado', required=True, default='pending', index=True)
    nit = fields.Char('NIT')
    partner_id = fields.Many2one('res.partner', 'Tercero', check_company=True)
    rut_date = fields.Date('Fecha del RUT')
    message = fields.Char('Resultado')
    applied_html = fields.Html('Cambios aplicados', sanitize=False, readonly=True)
    review_html = fields.Html('Por revisar', sanitize=False, readonly=True)
    ai_used = fields.Boolean('Se usó IA')

    # ── Proceso ──────────────────────────────────────────────────────────

    def _process(self):
        """Read and apply each RUT; one failing file does not stop the others."""
        for line in self:
            batch = line.batch_id
            try:
                with self.env.cr.savepoint():
                    line.with_user(batch.user_id).with_company(batch.company_id)._process_one()
            except Exception as error:  # noqa: BLE001 - the error stays on the line
                if not isinstance(error, UserError):
                    _logger.exception('RUT update: error processing %s', line.name)
                line.write({'state': 'error', 'message': str(error.args[0] if error.args else error)[:500]})
            if not modules.module.current_test:
                self.env.cr.commit()

    def _process_one(self):
        self.ensure_one()
        attachment = self.attachment_id.sudo()
        mimetype = attachment.mimetype if attachment.mimetype in MIMETYPES.values() else \
            MIMETYPES.get((self.name or '').rsplit('.', 1)[-1].lower())
        if not mimetype:
            raise UserError(_('Solo se leen RUT en PDF, JPG o PNG.'))
        data = attachment.raw or b''
        extension = next(ext for ext, mime in MIMETYPES.items() if mime == mimetype)
        wizard = self.env['rut.partner.wizard'].create({
            'mode': 'update',
            'channel': 'documents',
            'company_id': self.company_id.id,
            'rut_file': base64.b64encode(data),
            'rut_filename': self.name if self.name.lower().endswith('.' + extension) else 'rut.' + extension,
        })
        values, sources = wizard._read_rut(data, mimetype)
        nit = rut_parser.digits(values.get('nit'))
        self.write({'nit': nit, 'ai_used': wizard.ai_used})
        partners = self._find_partners(nit)
        if not partners:
            self.write({'state': 'not_found', 'message': _('No hay un tercero con el NIT %s.', nit or '-')})
            return
        if len(partners) > 1:
            self.write({'state': 'review', 'message': _(
                'Hay %(count)s terceros con el NIT %(nit)s: %(names)s.', count=len(partners), nit=nit,
                names=', '.join(partners.mapped('display_name')))})
            return
        partner = partners
        wizard.partner_id = partner
        wizard._apply_reading(values, sources)
        self.write({'partner_id': partner.id, 'rut_date': wizard.rut_date})
        if self.document_id and not self.document_id.partner_id:
            self.document_id.sudo().partner_id = partner
        state, message = wizard._check_field('dv')
        if state == 'red':
            raise UserError(message)
        if wizard.rut_date and partner.rut_date and wizard.rut_date < partner.rut_date:
            self.write({'state': 'review', 'message': _(
                'El RUT es del %(rut)s y el tercero ya tiene uno del %(partner)s: no se aplicó.',
                rut=wizard.rut_date, partner=partner.rut_date)})
            return
        apply, review = self._split_changes(wizard)
        if apply:
            self._apply(wizard, apply, review)
        self.write({
            'state': 'review' if review else ('done' if apply else 'no_changes'),
            'message': _('%(applied)s cambios aplicados, %(review)s por revisar.',
                         applied=len(apply), review=len(review)) if apply or review else _('El tercero ya está al día.'),
            'review_html': self._changes_html(wizard, review) if review else False,
        })

    def _find_partners(self, nit):
        """Companies and persons (not contacts of a company) with the NIT, with or without DV."""
        if not nit:
            return self.env['res.partner']
        return self.env['res.partner'].search([
            ('vat', 'in', self.env['rut.partner.wizard']._vat_variants(nit)), ('parent_id', '=', False),
            ('company_id', 'in', (self.company_id.id, False)),
        ])

    @api.model
    def _split_changes(self, wizard):
        """Differences of the RUT: (applied alone, to review with its reason)."""
        sources = json.loads(wizard.field_sources or '{}')
        partner = wizard.partner_id
        apply, review = [], {}
        for name in wizard.line_ids.mapped('field_name'):
            current = wizard._raw(name, partner)
            state, message = wizard._check_field(name)
            if name in TAX_FIELDS:
                review[name] = message if state else _('Dato tributario: lo confirma una persona.')
            elif state in ('red', 'yellow'):
                review[name] = message
            elif current and sources.get(name) == 'ai':
                review[name] = _('Leído por la IA sobre un dato que ya existía.')
            elif current and name in IDENTITY_FIELDS:
                review[name] = _('Cambia la identificación del tercero.')
            else:
                apply.append(name)
        return apply, review

    def _apply(self, wizard, names, review):
        partner = wizard.partner_id
        previous = {name: wizard._display(name, partner) for name in names}
        values = wizard._partner_values(names)
        if wizard.company_type == 'person' and set(names) & {'lastname1', 'lastname2', 'name1', 'name2'}:
            values['name'] = wizard._person_name()
        if 'city_id' in names:
            values['city'] = wizard.city_id.name or False
        partner.write(values)
        title = _('Tercero actualizado con el RUT (carga masiva desde Documentos).')
        if review:
            title += ' ' + _('Pendiente de revisión: %s.', ', '.join(wizard._fields[name].string for name in review))
        wizard._after_save(partner, title, previous)
        self.applied_html = Markup('<ul>%s</ul>') % Markup('').join(
            Markup('<li><b>%s</b>: %s → %s</li>') % (wizard._fields[name].string, old or '-', wizard._display(name))
            for name, old in previous.items())

    @api.model
    def _changes_html(self, wizard, review):
        partner = wizard.partner_id
        return Markup('<ul>%s</ul>') % Markup('').join(
            Markup('<li><b>%s</b>: %s → %s <span class="text-muted">(%s)</span></li>') % (
                wizard._fields[name].string, wizard._display(name, partner) or '-', wizard._display(name) or '-', reason)
            for name, reason in review.items())

    # ── Acciones del usuario ─────────────────────────────────────────────

    def action_retry(self):
        self.filtered(lambda line: line.state in ('error', 'not_found', 'review')).write(
            {'state': 'pending', 'message': False, 'review_html': False})
        self.env.ref('odone_partner_rut_ai.ir_cron_rut_update')._trigger()
        return True

    def action_open_wizard(self):
        """Review the differences (or create the partner) in the RUT assistant."""
        self.ensure_one()
        wizard = self.env['rut.partner.wizard'].with_context(rut_update_line_id=self.id).create({
            'mode': 'update' if self.partner_id else 'create',
            'partner_id': self.partner_id.id,
            'channel': 'documents',
            'rut_file': self.attachment_id.sudo().datas,
            'rut_filename': self.name,
        })
        return wizard.action_read()

    def action_open_partner(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'res.partner', 'res_id': self.partner_id.id,
                'view_mode': 'form'}


class RutPartnerWizard(models.TransientModel):
    _inherit = 'rut.partner.wizard'

    channel = fields.Selection(selection_add=[('documents', 'Carga masiva desde Documentos')],
                               ondelete={'documents': 'set default'})

    def _rut_update_line_done(self, partner):
        """Opened from a line of a bulk update: the line is reviewed once the user confirms."""
        line_id = self.env.context.get('rut_update_line_id')
        if line_id and partner:
            self.env['rut.update.line'].browse(line_id).write({
                'state': 'reviewed', 'partner_id': partner.id,
                'message': _('Revisado por %s.', self.env.user.name)})

    def action_apply_changes(self):
        result = super().action_apply_changes()
        self._rut_update_line_done(self.partner_id)
        return result

    def action_create_partner(self):
        result = super().action_create_partner()
        if isinstance(result, dict) and result.get('res_model') == 'res.partner':
            self._rut_update_line_done(self.env['res.partner'].browse(result.get('res_id')))
        return result
