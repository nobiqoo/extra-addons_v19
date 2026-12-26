# -*- coding: utf-8 -*-
"""
ICA and ReteICA settings of a municipality, versioned by validity dates. The rates by
activity extend the city's ISIC table of the localization (res.city.classification),
which has no validity dates and is used when the version has no rate of its own.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

ICA_PERIODICITIES = [
    ('monthly', 'Mensual'),
    ('bimonthly', 'Bimestral'),
    ('four_monthly', 'Cuatrimestral'),
    ('annual', 'Anual'),
]


class L10nCoTaxMunicipality(models.Model):
    _name = 'l10n_co.tax.municipality'
    _description = 'Configuración de ICA y ReteICA del municipio'
    _inherit = ['mail.thread']
    _order = 'city_id, date_from desc'
    _check_company_auto = True

    city_id = fields.Many2one('res.city', 'Municipio', required=True, index=True, tracking=True)
    company_id = fields.Many2one(
        'res.company', 'Compañía',
        help='Vacío: configuración de la localización, para todas las compañías. La de la '
             'compañía prevalece (por ejemplo, para la periodicidad).')
    date_from = fields.Date('Vigente desde', required=True, tracking=True)
    date_to = fields.Date('Vigente hasta', tracking=True)
    active = fields.Boolean(default=True)
    norm = fields.Char('Norma', help='Estatuto o acuerdo que soporta esta versión.')

    # ── ICA ──────────────────────────────────────────────────────────────
    ica_form_id = fields.Many2one('l10n_co.tax.form', 'Formulario de ICA', domain=[('form_type', 'in', ('ica_bogota', 'fun_ica'))])
    ica_periodicity = fields.Selection(ICA_PERIODICITIES, 'Periodicidad del ICA', default='annual', tracking=True)
    ica_bimonthly_uvt = fields.Float(
        'Bimestral si el impuesto del año anterior supera (UVT)',
        help='Vacío si el municipio fija una sola periodicidad.')
    ads_rate = fields.Float(
        'Avisos y tableros (% del ICA)', default=15.0,
        help='Se liquida solo si la compañía declara avisos y tableros en el municipio.')
    bomberil_rate = fields.Float('Sobretasa bomberil (%)', digits=(16, 4))
    bomberil_min_income_uvt = fields.Float(
        'Sobretasa bomberil desde ingresos netos de (UVT)',
        help='Solo están obligados quienes superan estos ingresos netos. Vacío: todos los declarantes de ICA.')
    bomberil_base = fields.Selection(
        [('ica', 'Impuesto de industria y comercio'), ('ica_ads', 'ICA más avisos y tableros')],
        'Base de la sobretasa bomberil', default='ica')
    advance_rate = fields.Float('Anticipo (% del impuesto)', help='Solo en los municipios que cobran anticipo del ICA.')
    discount_rate = fields.Float('Descuento por pronto pago (%)')
    discount_note = fields.Char('Condición del descuento')
    activity_ids = fields.One2many(
        'l10n_co.tax.municipality.activity', 'municipality_id', 'Tarifas por actividad', copy=True)

    # ── ReteICA ──────────────────────────────────────────────────────────
    reteica_form_id = fields.Many2one(
        'l10n_co.tax.form', 'Formulario de ReteICA', domain=[('form_type', 'in', ('reteica_bogota', 'reteica_municipal'))])
    reteica_periodicity = fields.Selection(ICA_PERIODICITIES, 'Periodicidad de ReteICA', default='bimonthly', tracking=True)
    reteica_base_goods_uvt = fields.Float('Base mínima compras (UVT)')
    reteica_base_services_uvt = fields.Float('Base mínima servicios (UVT)')
    reteica_account_codes = fields.Char(
        'Cuentas de ReteICA', default='2368',
        help='Prefijos de las cuentas de ReteICA por pagar de este municipio, separados por coma. '
             'Sirven de control de la declaración.')
    note = fields.Html('Notas')

    @api.depends('city_id', 'date_from', 'company_id')
    def _compute_display_name(self):
        for municipality in self:
            name = '%s (%s)' % (municipality.city_id.name or '', municipality.date_from or '')
            if municipality.company_id:
                name += ' · %s' % municipality.company_id.name
            municipality.display_name = name

    @api.constrains('date_from', 'date_to', 'city_id', 'company_id', 'active')
    def _check_validity(self):
        for municipality in self.filtered('active'):
            if municipality.date_to and municipality.date_to < municipality.date_from:
                raise ValidationError(_('La vigencia final no puede ser anterior a la inicial.'))
            domain = [
                ('id', '!=', municipality.id),
                ('city_id', '=', municipality.city_id.id),
                ('company_id', '=', municipality.company_id.id),
                '|', ('date_to', '=', False), ('date_to', '>=', municipality.date_from),
            ]
            if municipality.date_to:
                domain.append(('date_from', '<=', municipality.date_to))
            if self.search_count(domain):
                raise ValidationError(_(
                    '%(city)s ya tiene una configuración vigente en esas fechas. Cierre la anterior '
                    'con "Vigente hasta" antes de crear la nueva.', city=municipality.city_id.name))

    @api.model
    def _get_municipality(self, city, date, company):
        """Version in force on ``date``: the company's first, then the localization's."""
        versions = self.search([
            ('city_id', '=', city.id),
            ('company_id', 'in', (company.id, False)),
            ('date_from', '<=', date),
            '|', ('date_to', '=', False), ('date_to', '>=', date),
        ])
        return versions.sorted(lambda version: (bool(version.company_id), version.date_from), reverse=True)[:1]

    def _get_activity_rate(self, classification, company):
        """ICA rate per mil of ``classification`` (CIIU) and where it comes from.

        The version's own table goes first; the localization's ISIC table of the city
        (rate of its tax, in percent) is the fallback.
        """
        self.ensure_one()
        activity = self.activity_ids.filtered(lambda line: line.classification_id == classification)[:1]
        if activity:
            return activity.rate_per_mil, _('Tarifas por actividad de %(version)s', version=self.display_name)
        city_rate = self.env['res.city.classification'].search([
            ('city_id', '=', self.city_id.id),
            ('classification_id', '=', classification.id),
            ('company_id', 'in', (company.id, False)),
        ], limit=1)
        if city_rate:
            return abs(city_rate.tax_id.amount) * 10, _('Ficha de Ciudades: %(tax)s', tax=city_rate.tax_id.name)
        return 0.0, ''


class L10nCoTaxMunicipalityActivity(models.Model):
    _name = 'l10n_co.tax.municipality.activity'
    _description = 'Tarifa de ICA por actividad'
    _order = 'municipality_id, classification_id'

    municipality_id = fields.Many2one('l10n_co.tax.municipality', 'Municipio', required=True, ondelete='cascade', index=True)
    classification_id = fields.Many2one('res.partner.classification', 'CIIU', required=True)
    local_code = fields.Char('Código de la actividad en el municipio')
    rate_per_mil = fields.Float('Tarifa (por mil)', digits=(16, 3), required=True)
    norm = fields.Char('Fuente', help='Artículo del estatuto o del acuerdo de donde sale la tarifa.')

    _activity_uniq = models.Constraint(
        'UNIQUE(municipality_id, classification_id)', 'La actividad ya tiene tarifa en esta versión del municipio.')
