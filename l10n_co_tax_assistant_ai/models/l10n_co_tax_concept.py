# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

TAX_KINDS = [
    ('withholding', 'Retención en la fuente a título de renta'),
    ('self_withholding', 'Autorretención de renta'),
    ('withholding_received', 'Retención de renta que le practicaron'),
    ('vat_generated', 'IVA generado'),
    ('vat_deductible', 'IVA descontable'),
    ('vat_base', 'Base de IVA sin impuesto (exento, excluido, no gravado)'),
    ('vat_withholding', 'Retención de IVA (ReteIVA) practicada'),
    ('vat_withholding_received', 'ReteIVA que le practicaron'),
    ('ica', 'ICA'),
    ('ica_withholding', 'Retención de ICA (ReteICA) practicada'),
    ('ica_withholding_received', 'ReteICA o autorretención de ICA que le practicaron'),
    ('stamp', 'Impuesto de timbre'),
    ('other', 'Otro'),
]


class L10nCoTaxConcept(models.Model):
    _name = 'l10n_co.tax.concept'
    _description = 'Concepto tributario'
    _order = 'tax_kind, sequence, name'
    _parent_store = True

    _code_uniq = models.Constraint('UNIQUE(code)', 'Ya existe un concepto con ese código.')

    name = fields.Char('Nombre', required=True, translate=True)
    code = fields.Char('Código', required=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    tax_kind = fields.Selection(TAX_KINDS, 'Impuesto', required=True)
    parent_id = fields.Many2one(
        'l10n_co.tax.concept', 'Concepto del formulario', index=True, ondelete='restrict',
        help='Concepto que agrupa a este en el formulario. Ej.: "Transporte de carga" va en el renglón de "Servicios". '
             'Los renglones suman el concepto y todos los que dependen de él.')
    parent_path = fields.Char(index=True)
    child_ids = fields.One2many('l10n_co.tax.concept', 'parent_id', 'Conceptos específicos')
    description = fields.Text('Descripción', help='Qué pagos o ingresos entran en el concepto, en palabras del contador.')
    keywords = fields.Text(
        'Palabras clave', help='Separadas por coma. Ayudan al agente a reconocer el concepto en la descripción de la línea.')
    examples = fields.Text('Ejemplos', help='Casos reales de la compañía: el agente los usa como referencia.')
    ciiu_ids = fields.Many2many('res.partner.classification', string='CIIU típicos')
    norm = fields.Char('Norma')
    rate_ids = fields.One2many('l10n_co.tax.concept.rate', 'concept_id', 'Tarifas y bases', copy=True)
    tax_ids = fields.One2many(
        'account.tax', 'l10n_co_tax_concept_id', 'Impuestos de Odoo',
        domain=lambda self: [('company_id', 'in', self.env.companies.ids)])
    tax_count = fields.Integer('Impuestos', compute='_compute_tax_count')

    @api.depends('tax_ids')
    def _compute_tax_count(self):
        for concept in self:
            concept.tax_count = len(concept.tax_ids)

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for concept in self:
            concept.display_name = '[%s] %s' % (concept.code, concept.name) if concept.code else concept.name

    @api.constrains('parent_id')
    def _check_parent_id(self):
        if self._has_cycle():
            raise ValidationError(_('Un concepto no puede depender de sí mismo.'))

    def _get_rate(self, date, partner=None, classification=None):
        """Rate line in force on ``date`` for ``partner``; the most specific one wins.

        ``classification`` (CIIU) selects the rate of the self-withholding table.
        """
        self.ensure_one()
        partner_type = 'company' if partner and partner.commercial_partner_id.is_company else 'person'
        rates = self.rate_ids.filtered(
            lambda rate: rate.date_from <= date and (not rate.date_to or rate.date_to >= date)
            and rate.partner_type in ('all', partner_type if partner else 'all')
            and (not rate.classification_id or rate.classification_id == classification))
        return rates.sorted(
            lambda rate: (bool(rate.classification_id), rate.partner_type != 'all', rate.date_from), reverse=True)[:1]

    def _get_keywords(self):
        self.ensure_one()
        return [word.strip().lower() for word in (self.keywords or '').split(',') if word.strip()]


class L10nCoTaxConceptRate(models.Model):
    _name = 'l10n_co.tax.concept.rate'
    _description = 'Tarifa y base mínima del concepto'
    _order = 'concept_id, date_from desc, partner_type'

    concept_id = fields.Many2one('l10n_co.tax.concept', 'Concepto', required=True, ondelete='cascade', index=True)
    date_from = fields.Date('Desde', required=True)
    date_to = fields.Date('Hasta')
    partner_type = fields.Selection(
        [('all', 'Todos'), ('company', 'Personas jurídicas'), ('person', 'Personas naturales')],
        'Tercero', required=True, default='all')
    classification_id = fields.Many2one(
        'res.partner.classification', 'CIIU', help='Solo para tarifas por actividad económica (autorretención especial).')
    rate = fields.Float(
        'Tarifa (%)', digits=(16, 4),
        help='Porcentaje; para personas naturales, la de los declarantes de renta. '
             'Para ICA y ReteICA, por mil dividido entre 10 (11,04 ‰ = 1,104 %).')
    rate_non_declarant = fields.Float(
        'Tarifa no declarantes (%)', digits=(16, 4),
        help='Tarifa para personas naturales no declarantes de renta, cuando la norma la distingue.')
    base_min_uvt = fields.Float('Base mínima (UVT)', digits=(16, 2))
    base_min_amount = fields.Float(
        'Base mínima (pesos)', digits=(16, 0),
        help='Si se llena, prevalece sobre la base en UVT (bases que la norma fija en pesos).')
    norm = fields.Char('Norma')
    note = fields.Char('Nota')

    @api.constrains('date_from', 'date_to', 'partner_type', 'concept_id', 'classification_id')
    def _check_dates(self):
        for rate in self:
            if rate.date_to and rate.date_to < rate.date_from:
                raise ValidationError(_('La fecha final de la tarifa no puede ser anterior a la inicial.'))
            domain = [
                ('id', '!=', rate.id),
                ('concept_id', '=', rate.concept_id.id),
                ('partner_type', '=', rate.partner_type),
                ('classification_id', '=', rate.classification_id.id),
                '|', ('date_to', '=', False), ('date_to', '>=', rate.date_from),
            ]
            if rate.date_to:
                domain.append(('date_from', '<=', rate.date_to))
            if self.search_count(domain):
                raise ValidationError(_(
                    'El concepto %(concept)s ya tiene una tarifa vigente en esas fechas para ese tipo de tercero.',
                    concept=rate.concept_id.display_name))

    def _get_base_min(self, date):
        """Minimum base in pesos on ``date``."""
        self.ensure_one()
        if self.base_min_amount:
            return self.base_min_amount
        if not self.base_min_uvt:
            return 0.0
        return self.env['l10n_co.tax.year']._uvt_to_amount(self.base_min_uvt, date)
