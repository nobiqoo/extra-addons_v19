from odoo import api, fields, models, _
from odoo.exceptions import UserError
from odoo.tools import frozendict


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    invoice_origen_id = fields.Many2one(
        'account.move', string='Factura de origen', copy=False, index=True,
        check_company=True, ondelete='restrict', readonly=True)
    legalization_source_line_id = fields.Many2one(
        'account.move.line', string='Línea de factura de origen', copy=False,
        check_company=True, ondelete='restrict', readonly=True)

    @api.depends('invoice_origen_id', 'move_id.is_legalization_fe', 'discount_date')
    def _compute_term_key(self):
        super()._compute_term_key()
        for line in self:
            if line.term_key and line.move_id.is_legalization_fe and line.invoice_origen_id:
                line.term_key = frozendict(
                    **line.term_key, invoice_origen_id=line.invoice_origen_id.id)

    @api.depends('invoice_origen_id', 'invoice_origen_id.name',
                 'invoice_origen_id.invoice_origin', 'invoice_origen_id.webflor_invoice_number',
                 'invoice_origen_id.webflor_invoice_date')
    def _compute_name(self):
        super()._compute_name()
        for line in self:
            if (line.display_type == 'payment_term' and line.invoice_origen_id
                    and line.move_id.is_legalization_fe and not line.move_id.inalterable_hash):
                line.name = line.invoice_origen_id._legalization_receivable_label()

    def remove_move_reconcile(self):
        moves = self.move_id
        if moves.filtered(lambda m: m.reversion_id or m.legalization_reversal_of_id.reversion_id == m):
            raise UserError(_('No se puede desconciliar un Factura reversada para legalización.'))
        return super().remove_move_reconcile()
