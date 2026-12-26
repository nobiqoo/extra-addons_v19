from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    hseq_arl_history_ids = fields.One2many(
        'hseq.company.arl', 'company_id', string='Historial de ARL')
    hseq_arl_id = fields.Many2one(
        'hseq.arl', string='ARL vigente', compute='_compute_hseq_arl_id')

    def _compute_hseq_arl_id(self):
        today = fields.Date.context_today(self)
        for company in self:
            company.hseq_arl_id = company._hseq_get_arl(today)

    def _hseq_get_arl(self, on_date=None):
        """ARL de la compañía en la fecha dada (por defecto, hoy)."""
        self.ensure_one()
        on_date = on_date or fields.Date.context_today(self)
        return self.env['hseq.company.arl'].sudo().search([
            ('company_id', '=', self.id),
            ('date_from', '<=', on_date),
            '|', ('date_to', '=', False), ('date_to', '>=', on_date),
        ], limit=1).arl_id.sudo(False)

    def _hseq_next_sequence(self, code):
        """Siguiente consecutivo de `code` propio de la compañía.

        Si la compañía no tiene su secuencia, se crea copiando la plantilla
        global, para que cada sociedad lleve su numeración (NC/2026/0001...).
        """
        self.ensure_one()
        Sequence = self.env['ir.sequence'].sudo()
        sequence = Sequence.search([('code', '=', code), ('company_id', '=', self.id)], limit=1)
        if not sequence:
            template = Sequence.search([('code', '=', code), ('company_id', '=', False)], limit=1)
            if not template:
                return '/'
            sequence = template.copy({'company_id': self.id, 'number_next': 1})
        return sequence.next_by_id()
