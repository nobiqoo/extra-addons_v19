from odoo import api, fields, models, _
from odoo.exceptions import UserError


def result_action(moves, title):
    action = {'type': 'ir.actions.act_window', 'name': title,
              'res_model': 'account.move', 'view_mode': 'list,form',
              'domain': [('id', 'in', moves.ids)]}
    if len(moves) == 1:
        action.update(view_mode='form', res_id=moves.id)
    return action


class InvoiceReverse(models.TransientModel):
    _name = 'geoflora.invoice.reverse'
    _description = 'Reversar FACTURAS para legalización'

    move_ids = fields.Many2many('account.move', required=True, string='FACTURAS', readonly=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    date = fields.Date('Fecha de reversión', required=True, default=fields.Date.context_today)
    journal_id = fields.Many2one(
        'account.journal', string='Diario de reversión', required=True, check_company=True,
        domain="[('company_id', '=', company_id), ('type', '=', 'sale'), "
               "('is_einvoicing', '=', False), ('legalization_role', 'in', ['invoice', 'reversal'])]")

    @api.model
    def default_get(self, names):
        values = super().default_get(names)
        company_id = values.get('company_id', self.env.company.id)
        journal = self.env['account.journal'].search([
            ('company_id', '=', company_id), ('type', '=', 'sale'),
            ('is_einvoicing', '=', False), ('legalization_role', '=', 'reversal')], limit=1)
        if journal and 'journal_id' in names and not values.get('journal_id'):
            values['journal_id'] = journal.id
        return values

    def action_reverse(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            reversals = self.move_ids._legalization_reverse(self.date, self.journal_id)
        return result_action(reversals, _('Reversiones de legalización'))


class InvoiceLegalize(models.TransientModel):
    _name = 'geoflora.invoice.legalize'
    _description = 'Generar factura acumulada de FACTURAS'

    document_type = fields.Selection([
        ('electronic', 'FE de exportación'), ('internal', 'Acumulada interna (sin FE)'),
    ], required=True, default='electronic', readonly=True, string='Tipo de documento')

    move_ids = fields.Many2many('account.move', required=True, string='FACTURAS', readonly=True)
    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    date = fields.Date('Fecha de factura', required=True, default=fields.Date.context_today)
    journal_id = fields.Many2one(
        'account.journal', string='Diario de la factura acumulada', required=True, check_company=True,
        domain="[('company_id', '=', company_id), ('type', '=', 'sale'), "
               "('active', '=', True), ('is_einvoicing', '=', document_type == 'electronic'), "
               "('legalization_role', '=', 'fe' if document_type == 'electronic' else 'invoice')]")
    is_electronic_journal = fields.Boolean(related='journal_id.is_einvoicing')
    maturity_mode = fields.Selection([
        ('source', 'Según la factura'), ('fe', 'Según el plazo de la factura acumulada'),
    ], string='Vencimiento de las cuotas', required=True, default='source')
    payment_term_id = fields.Many2one('account.payment.term', string='Plazo de pago de la factura acumulada',
                                     check_company=True)
    post_and_send = fields.Boolean('Publicar y enviar a la DIAN', default=False)

    post_internal = fields.Boolean('Publicar factura acumulada', default=False)

    @api.model
    def default_get(self, names):
        values = super().default_get(names)
        mode = values.get('document_type', self.env.context.get('default_document_type', 'electronic'))
        company_id = values.get('company_id', self.env.company.id)
        domain = [('company_id', '=', company_id), ('active', '=', True), ('type', '=', 'sale'),
                  ('is_einvoicing', '=', mode == 'electronic'),
                  ('legalization_role', '=', 'fe' if mode == 'electronic' else 'invoice')]
        journal = self.env['account.journal'].browse(values.get('journal_id')).exists()
        if not journal or not journal.filtered_domain(domain):
            journal = self.env['account.journal'].search(domain, limit=1)
        if 'journal_id' in names:
            values['journal_id'] = journal.id if journal else False
        return values

    @api.onchange('journal_id')
    def _onchange_journal_id(self):
        self.post_and_send = False
        self.post_internal = False

    def action_create_fe(self):
        self.ensure_one()
        self.move_ids._legalization_check_journal(
            self.journal_id, ('fe',) if self.document_type == 'electronic' else ('invoice',))
        if self.maturity_mode == 'fe' and not self.payment_term_id:
            raise UserError(_('Seleccione el plazo de pago de la factura acumulada.'))
        if self.post_and_send and not self.is_electronic_journal:
            raise UserError(_('Este diario no es electrónico. Use Publicar factura acumulada, sin envío DIAN.'))
        if self.post_internal and self.is_electronic_journal:
            raise UserError(_('La publicación sin FE requiere un diario no electrónico.'))
        if self.post_and_send and self.company_id.type_einvoicing != 'edi_dir':
            raise UserError(_('La compañía debe tener configurado el envío directo a la DIAN.'))
        with self.env.cr.savepoint():
            invoices = self.move_ids._legalization_create_fe(
                self.date, self.journal_id, self.maturity_mode,
                self.payment_term_id if self.maturity_mode == 'fe' else False)
            if self.post_and_send:
                # The existing connector sends on posting singleton invoices.
                # Do not call its bulk sender (it commits/rolls back internally).
                for invoice in invoices:
                    invoice.fe_send_later = False
                    invoice.action_post()
            elif self.post_internal:
                invoices.action_post()
        return result_action(invoices, _('Facturas acumuladas de legalización'))
