from odoo import _, fields, models
from odoo.exceptions import UserError


class HseqHolidayGenerate(models.TransientModel):
    _name = 'hseq.holiday.generate'
    _description = 'Generar festivos de Colombia'

    year = fields.Integer(
        string='Año', required=True,
        default=lambda self: fields.Date.context_today(self).year + 1)

    def action_generate(self):
        self.ensure_one()
        if not 1984 <= self.year <= 2200:
            raise UserError(_('Indique un año válido.'))
        created = self.env['hseq.holiday']._generate_colombia_holidays([self.year])
        return {
            'type': 'ir.actions.act_window',
            'name': _('Festivos %s', self.year),
            'res_model': 'hseq.holiday',
            'view_mode': 'list',
            'domain': [('year', '=', self.year)],
            'help': _('Se crearon %s festivos.', len(created)),
        }
