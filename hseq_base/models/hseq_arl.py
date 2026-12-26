from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class HseqArl(models.Model):
    _name = 'hseq.arl'
    _description = 'Administradora de Riesgos Laborales (ARL)'
    _inherit = ['mail.thread']
    _order = 'name'

    partner_id = fields.Many2one('res.partner', string='Contacto', required=True, tracking=True)
    name = fields.Char(related='partner_id.name', store=True, string='ARL')
    vat = fields.Char(related='partner_id.vat', string='NIT')
    code = fields.Char(string='Código', help='Código de la administradora en la PILA.')
    active = fields.Boolean(default=True)
    portal_url = fields.Char(string='Portal de reporte')
    report_email = fields.Char(string='Correo de reporte')
    report_phone = fields.Char(string='Línea de atención')
    advisor_name = fields.Char(string='Asesor asignado')
    advisor_email = fields.Char(string='Correo del asesor')
    advisor_phone = fields.Char(string='Teléfono del asesor')
    company_arl_ids = fields.One2many('hseq.company.arl', 'arl_id', string='Compañías afiliadas')
    note = fields.Html(string='Notas')

    _partner_unique = models.Constraint(
        'unique(partner_id)',
        'Ese contacto ya está registrado como ARL.',
    )


class HseqCompanyArl(models.Model):
    _name = 'hseq.company.arl'
    _description = 'Historial de ARL por compañía'
    _order = 'company_id, date_from desc'

    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, index=True, ondelete='cascade',
        default=lambda self: self.env.company)
    arl_id = fields.Many2one('hseq.arl', string='ARL', required=True, ondelete='restrict')
    date_from = fields.Date(string='Desde', required=True)
    date_to = fields.Date(string='Hasta')
    policy_number = fields.Char(string='N.º de póliza / contrato')
    note = fields.Char(string='Observación')

    @api.constrains('company_id', 'date_from', 'date_to')
    def _check_dates(self):
        for record in self:
            if record.date_to and record.date_to < record.date_from:
                raise ValidationError(_('La fecha final no puede ser anterior a la inicial.'))
            domain = [
                ('id', '!=', record.id),
                ('company_id', '=', record.company_id.id),
                '|', ('date_to', '=', False), ('date_to', '>=', record.date_from),
            ]
            if record.date_to:
                domain.append(('date_from', '<=', record.date_to))
            overlap = self.search(domain, limit=1)
            if overlap:
                raise ValidationError(_(
                    '%(company)s ya tiene la ARL %(arl)s en un periodo que se cruza con este.',
                    company=record.company_id.name, arl=overlap.arl_id.name))
