# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class L10nCoTaxReturnFilingWizard(models.TransientModel):
    _name = 'l10n_co.tax.return.filing.wizard'
    _description = 'Marcar la declaración como presentada'

    return_id = fields.Many2one('l10n_co.tax.return', 'Declaración', required=True)
    official_number = fields.Char('Número de formulario', required=True)
    filing_date = fields.Date('Fecha de presentación', required=True)
    payment_date = fields.Date('Fecha de pago')
    official_pdf = fields.Binary('Formulario oficial (PDF)', required=True)
    official_pdf_name = fields.Char()

    @api.constrains('official_pdf_name')
    def _check_pdf(self):
        for wizard in self:
            if wizard.official_pdf_name and not wizard.official_pdf_name.lower().endswith('.pdf'):
                raise UserError(_('Adjunte el formulario oficial en PDF.'))

    def action_confirm(self):
        """The return is marked filed with the official PDF and number (CA-07); nothing is sent to the authorities."""
        self.ensure_one()
        tax_return = self.return_id
        tax_return._check_state('approved')
        if not self.env.user.has_group('l10n_co_tax_assistant_ai.group_tax_return_approver'):
            raise UserError(_('Solo un aprobador de declaraciones puede marcarla como presentada.'))
        tax_return.write({
            'state': 'filed', 'official_number': self.official_number, 'filing_date': self.filing_date,
            'payment_date': self.payment_date, 'official_pdf': self.official_pdf,
            'official_pdf_name': self.official_pdf_name or '%s.pdf' % self.official_number,
            'filed_by': self.env.user.id,
        })
        attachment = self.env['ir.attachment'].create({
            'name': self.official_pdf_name or '%s.pdf' % self.official_number, 'datas': self.official_pdf,
            'res_model': tax_return._name, 'res_id': tax_return.id, 'mimetype': 'application/pdf',
        })
        tax_return.message_post(
            body=_('Presentada con el formulario %(number)s el %(date)s.', number=self.official_number, date=self.filing_date),
            attachment_ids=attachment.ids)
        # Lectura del PDF oficial y comparación con el borrador: nunca bloquea la presentación
        tax_return._compare_filed_pdf()
        if tax_return._months_late() and not tax_return.penalty_amount:
            tax_return.message_post(body=_(
                'Ojo: se presentó después del vencimiento (%s) y el borrador aprobado no traía sanción.', tax_return.due_date))
        return {'type': 'ir.actions.act_window_close'}
