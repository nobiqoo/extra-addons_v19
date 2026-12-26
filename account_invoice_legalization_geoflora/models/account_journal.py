from odoo import api, fields, models, _
from odoo.exceptions import ValidationError


class AccountJournal(models.Model):
    _inherit = 'account.journal'

    legalization_role = fields.Selection([
        ('invoice', 'FACTURAS, reversión y acumulación (sin FE)'),
        ('reversal', 'Reversión de FACTURAS'),
        ('fe', 'FE de legalización (exportación)'),
    ], string='Uso en legalización Geoflora', copy=False)

    @api.constrains('legalization_role', 'type', 'is_einvoicing')
    def _check_legalization_role(self):
        for journal in self.filtered('legalization_role'):
            if journal.type != 'sale':
                raise ValidationError(_('Los diarios de legalización deben ser diarios de venta.'))
            if journal.is_einvoicing != (journal.legalization_role == 'fe'):
                raise ValidationError(_(
                    'Solo el diario FE de legalización debe tener activa la facturación electrónica.'))
