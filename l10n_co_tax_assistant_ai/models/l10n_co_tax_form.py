# -*- coding: utf-8 -*-
"""
Official forms and their lines (renglones), versioned by validity dates so that a new
design or a new rule of the authority is loaded as data instead of code.
"""
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import float_round
from odoo.tools.safe_eval import safe_eval

FORM_TYPES = [
    ('f350', 'F350 Retención en la fuente'),
    ('f300', 'F300 IVA'),
    ('ica_bogota', 'ICA Bogotá (formulario propio)'),
    ('reteica_bogota', 'ReteICA Bogotá'),
    ('fun_ica', 'ICA (Formulario Único Nacional)'),
    ('reteica_municipal', 'ReteICA otros municipios'),
]
MUNICIPAL_FORM_TYPES = ('ica_bogota', 'reteica_bogota', 'fun_ica', 'reteica_municipal')

COMPUTE_METHODS = [
    ('concept_base', 'Base de conceptos'),
    ('concept_tax', 'Impuesto de conceptos'),
    ('tag', 'Etiquetas fiscales'),
    ('account', 'Saldo o movimiento de cuentas'),
    ('formula', 'Operación con otros renglones'),
    ('system', 'Cálculo del asistente'),
    ('manual', 'Valor digitado'),
]
# Values computed in Python by the return: they need data outside one sum of journal items
SYSTEM_KEYS = [
    ('previous_balance', 'Saldo a favor del periodo anterior'),
    ('penalty', 'Sanción por extemporaneidad'),
    ('interest', 'Intereses moratorios'),
    ('prorate_non_deductible', 'IVA no descontable por prorrateo (art. 490 E.T.)'),
    ('vat_untaxed_exempt', 'IVA: ingresos exentos sin impuesto (cuentas de la configuración)'),
    ('vat_untaxed_excluded', 'IVA: ingresos excluidos sin impuesto (cuentas de la configuración)'),
    ('vat_untaxed_not_taxed', 'IVA: ingresos no gravados sin impuesto (cuentas de la configuración)'),
    ('vat_untaxed_purchases', 'IVA: compras sin impuesto de IVA'),
    ('ica_gross_income', 'ICA: ingresos brutos del municipio'),
    ('ica_outside_income', 'ICA: ingresos fuera del municipio'),
    ('ica_tax_by_activity', 'ICA: impuesto por actividad CIIU'),
    ('ica_ads', 'ICA: avisos y tableros'),
    ('ica_bomberil', 'ICA: sobretasa bomberil'),
    ('ica_advance', 'ICA: anticipo del periodo siguiente'),
    ('ica_previous_advance', 'ICA: anticipo liquidado el periodo anterior'),
    ('ica_withholdings_received', 'ICA: retenciones y autorretenciones que le practicaron'),
]
AMOUNT_FIELDS = [
    ('balance', 'Saldo (débito - crédito)'),
    ('credit_balance', 'Saldo crédito (crédito - débito)'),
    ('debit', 'Débitos'),
    ('credit', 'Créditos'),
]
PARTNER_TYPES = [
    ('all', 'Todos'),
    ('company', 'Personas jurídicas'),
    ('person', 'Personas naturales'),
]
MOVE_SCOPES = [
    ('all', 'Facturas y notas'),
    ('invoices', 'Sin notas crédito'),
    ('refunds', 'Solo notas crédito'),
]
ROUNDINGS = [
    ('thousand', 'Múltiplo de mil'),
    ('unit', 'Pesos'),
    ('none', 'Sin redondeo'),
]
FORMULA_TOKEN = re.compile(r'\[([A-Za-z0-9_.]+)\]')


def formula_codes(formula):
    """Line codes referenced in ``formula`` as ``[code]``."""
    return FORMULA_TOKEN.findall(formula or '')


def formula_variable(code):
    return 'r_%s' % re.sub(r'\W', '_', code)


def evaluate_formula(formula, values):
    """Evaluate ``formula`` with ``values`` {code: amount}; missing codes count as zero."""
    expression = FORMULA_TOKEN.sub(lambda match: formula_variable(match.group(1)), formula)
    context = {formula_variable(code): values.get(code, 0.0) for code in formula_codes(formula)}
    context.update({'max': max, 'min': min, 'abs': abs, 'round': round})
    return safe_eval(expression, context)


class L10nCoTaxForm(models.Model):
    _name = 'l10n_co.tax.form'
    _description = 'Formulario de declaración tributaria'
    _order = 'form_type, date_from desc'

    name = fields.Char('Nombre', required=True)
    form_type = fields.Selection(FORM_TYPES, 'Declaración', required=True, index=True)
    authority = fields.Selection(
        [('dian', 'DIAN'), ('sdh', 'Secretaría Distrital de Hacienda de Bogotá'), ('municipality', 'Municipio')],
        'Entidad', compute='_compute_authority', store=True)
    version = fields.Char('Versión', help='Año o número de la versión del formulario.')
    norm = fields.Char('Norma', help='Resolución que prescribe el formulario.')
    date_from = fields.Date('Vigente desde', required=True)
    date_to = fields.Date('Vigente hasta', help='Vacío mientras sea la versión vigente.')
    city_id = fields.Many2one(
        'res.city', 'Municipio',
        help='Solo para ReteICA de otros municipios cuando el municipio tiene su propio '
             'formulario. Vacío: el formulario sirve para cualquier municipio.')
    company_id = fields.Many2one(
        'res.company', 'Compañía',
        help='Vacío: formulario de la localización, para todas las compañías.')
    active = fields.Boolean(default=True)
    line_ids = fields.One2many('l10n_co.tax.form.line', 'form_id', 'Renglones', copy=True)
    line_count = fields.Integer('Renglones con valor', compute='_compute_line_count')
    payment_line_code = fields.Char(
        'Renglón del total a pagar', help='Código del renglón que es el valor a pagar con el formulario.')
    favor_line_code = fields.Char(
        'Renglón del saldo a favor', help='Código del renglón que pasa como saldo a favor al periodo siguiente.')
    penalty_base_code = fields.Char(
        'Renglón del impuesto a cargo', help='Base de la sanción por extemporaneidad y de los intereses moratorios.')
    income_base_code = fields.Char(
        'Renglón de los ingresos brutos', help='Base de la sanción cuando no hay impuesto a cargo (art. 641 E.T.).')
    ica_taxable_code = fields.Char('Renglón de ingresos gravables (ICA)', default='16')
    ica_tax_code = fields.Char('Renglón del impuesto de industria y comercio (ICA)', default='20')
    source_url = fields.Char('Formulario oficial', help='Enlace al formulario o instructivo de la entidad.')
    pdf_template = fields.Binary(
        'Plantilla PDF', attachment=True,
        help='Formulario oficial en blanco sobre el que se escribe el borrador. Prevalece sobre la plantilla de fábrica.')
    pdf_template_name = fields.Char()
    pdf_template_path = fields.Char(
        'Plantilla de fábrica', help='Ruta del PDF oficial dentro del módulo (la carga Od.One con cada versión del formulario).')
    pdf_layout = fields.Text(
        'Diseño del PDF', help='Posición de los datos del encabezado y de los detalles, en puntos desde la esquina superior '
                               'izquierda (JSON). Las casillas tienen su posición en cada renglón.')
    has_pdf_template = fields.Boolean(compute='_compute_has_pdf_template')
    note = fields.Html('Notas')

    @api.depends('form_type')
    def _compute_authority(self):
        for form in self:
            if form.form_type in ('f350', 'f300'):
                form.authority = 'dian'
            elif form.form_type in ('ica_bogota', 'reteica_bogota'):
                form.authority = 'sdh'
            else:
                form.authority = 'municipality'

    @api.depends('pdf_template', 'pdf_template_path')
    def _compute_has_pdf_template(self):
        for form in self:
            form.has_pdf_template = bool(form.pdf_template or form.pdf_template_path)

    @api.depends('line_ids.display_type')
    def _compute_line_count(self):
        for form in self:
            form.line_count = len(form.line_ids.filtered(lambda line: not line.display_type))

    @api.depends('name', 'version', 'date_from')
    def _compute_display_name(self):
        for form in self:
            form.display_name = '%s %s' % (form.name, form.version or form.date_from.year if form.date_from else '')

    @api.constrains('date_from', 'date_to', 'form_type', 'city_id', 'company_id', 'active')
    def _check_validity(self):
        for form in self.filtered('active'):
            if form.date_to and form.date_to < form.date_from:
                raise ValidationError(_('La vigencia final del formulario no puede ser anterior a la inicial.'))
            domain = [
                ('id', '!=', form.id),
                ('form_type', '=', form.form_type),
                ('city_id', '=', form.city_id.id),
                ('company_id', '=', form.company_id.id),
                '|', ('date_to', '=', False), ('date_to', '>=', form.date_from),
            ]
            if form.date_to:
                domain.append(('date_from', '<=', form.date_to))
            if self.search_count(domain):
                raise ValidationError(_(
                    'Ya hay una versión de %(form)s vigente en esas fechas. Cierre la anterior con '
                    '"Vigente hasta" antes de cargar la nueva.', form=form.name))

    @api.constrains('line_ids', 'payment_line_code', 'favor_line_code')
    def _check_lines(self):
        # Data files create the lines one by one; the tests check the forms once loaded
        if self.env.context.get('install_mode'):
            return
        for form in self:
            codes = form.line_ids.filtered(lambda line: not line.display_type).mapped('code')
            duplicated = {code for code in codes if codes.count(code) > 1}
            if duplicated:
                raise ValidationError(_('Renglones repetidos en %(form)s: %(codes)s',
                                        form=form.name, codes=', '.join(sorted(duplicated))))
            for code in (form.payment_line_code, form.favor_line_code):
                if code and code not in codes:
                    raise ValidationError(_('El renglón %(code)s no existe en %(form)s.', code=code, form=form.name))
            for line in form.line_ids.filtered(lambda line: line.compute_method == 'formula'):
                missing = set(formula_codes(line.formula)) - set(codes)
                if missing:
                    raise ValidationError(_(
                        'El renglón %(line)s usa renglones que no existen: %(codes)s',
                        line=line.code, codes=', '.join(sorted(missing))))
            form.line_ids._get_computation_order()

    @api.model
    def _get_form(self, form_type, date, company, city=None):
        """Version in force on ``date``: the company's own form first, then the localization's.

        For municipal forms, a form of the municipality goes before a generic one.
        """
        domain = [
            ('form_type', '=', form_type),
            ('date_from', '<=', date),
            '|', ('date_to', '=', False), ('date_to', '>=', date),
            ('company_id', 'in', (company.id, False)),
        ]
        if city:
            domain.append(('city_id', 'in', (city.id, False)))
        else:
            domain.append(('city_id', '=', False))
        forms = self.search(domain)
        forms = forms.sorted(lambda form: (bool(form.company_id), bool(form.city_id), form.date_from), reverse=True)
        if not forms:
            raise UserError(_(
                'No hay un formulario de %(form)s vigente al %(date)s. Cárguelo en Asistente de '
                'impuestos IA › Configuración › Formularios.',
                form=dict(FORM_TYPES)[form_type], date=date))
        return forms[0]


class L10nCoTaxFormLine(models.Model):
    _name = 'l10n_co.tax.form.line'
    _description = 'Renglón del formulario'
    _order = 'form_id, sequence, id'

    form_id = fields.Many2one('l10n_co.tax.form', 'Formulario', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(default=10)
    display_type = fields.Selection([('section', 'Sección')], 'Tipo de fila')
    code = fields.Char('Renglón', help='Número del renglón en el formulario oficial (o código interno).')
    name = fields.Char('Nombre', required=True)
    section = fields.Char('Sección')
    compute_method = fields.Selection(COMPUTE_METHODS, 'Cálculo', default='concept_tax')
    concept_ids = fields.Many2many('l10n_co.tax.concept', string='Conceptos')
    partner_type = fields.Selection(
        PARTNER_TYPES, 'Tercero', default='all',
        help='Separa lo practicado a personas jurídicas y a personas naturales cuando el formulario lo pide.')
    move_scope = fields.Selection(
        MOVE_SCOPES, 'Documentos', default='all', required=True,
        help='Las devoluciones van en renglones propios en el F300: los ingresos y compras brutos '
             'se calculan sin notas crédito y las devoluciones solo con ellas.')
    tag_ids = fields.Many2many(
        'account.account.tag', string='Etiquetas fiscales', domain=[('applicability', '=', 'taxes')])
    account_codes = fields.Char(
        'Cuentas', help='Prefijos separados por coma; un prefijo con "-" se excluye. Ej.: 2365, -236595')
    amount_field = fields.Selection(
        AMOUNT_FIELDS, 'Valor que suma', default='credit_balance',
        help='Para cálculos por cuentas o etiquetas: qué valor de los apuntes se suma.')
    formula = fields.Char(
        'Fórmula', help='Renglones entre corchetes, con + - * / y las funciones max, min, abs. '
                        'Ej.: max([82] - [85], 0)')
    system_key = fields.Selection(SYSTEM_KEYS, 'Cálculo especial')
    sign = fields.Selection([('1', 'Positivo'), ('-1', 'Negativo')], 'Signo', default='1', required=True)
    rounding = fields.Selection(ROUNDINGS, 'Redondeo', default='thousand', required=True)
    pdf_ref = fields.Char('Casilla del PDF', help='Ubicación del valor en el formulario oficial, si difiere del renglón.')
    is_control = fields.Boolean(
        'Cuadra contra cuentas', help='El total del renglón se compara con el movimiento de las cuentas de control.')
    control_account_codes = fields.Char('Cuentas de control', help='Prefijos separados por coma, como en Cuentas.')
    explanation = fields.Text('Cómo se calcula', help='Fórmula en palabras para los papeles de trabajo.')
    pdf_page = fields.Integer('Hoja del PDF', default=-1, help='Hoja de la plantilla donde va el valor (0 = primera). -1: no va en el PDF.')
    pdf_x = fields.Float('Borde derecho (pt)', digits=(16, 1))
    pdf_y = fields.Float('Línea base (pt)', digits=(16, 1))
    pdf_width = fields.Float('Ancho (pt)', digits=(16, 1))

    @api.constrains('display_type', 'code', 'compute_method', 'formula', 'system_key', 'concept_ids', 'account_codes', 'tag_ids')
    def _check_formula(self):
        for line in self.filtered(lambda line: not line.display_type):
            if not line.code:
                raise ValidationError(_('El renglón "%(name)s" necesita un número.', name=line.name))
            method = line.compute_method
            if method == 'formula':
                if not line.formula:
                    raise ValidationError(_('El renglón %(code)s necesita una fórmula.', code=line.code))
                try:
                    evaluate_formula(line.formula, {})
                except ZeroDivisionError:
                    pass
                except Exception as error:  # noqa: BLE001 - any syntax error is reported to the user
                    raise ValidationError(_('La fórmula del renglón %(code)s no es válida: %(error)s',
                                            code=line.code, error=error)) from error
            elif method == 'system' and not line.system_key:
                raise ValidationError(_('El renglón %(code)s necesita el cálculo especial.', code=line.code))
            elif method in ('concept_base', 'concept_tax') and not line.concept_ids:
                raise ValidationError(_('El renglón %(code)s necesita al menos un concepto.', code=line.code))
            elif method == 'account' and not line.account_codes:
                raise ValidationError(_('El renglón %(code)s necesita las cuentas.', code=line.code))
            elif method == 'tag' and not line.tag_ids:
                raise ValidationError(_('El renglón %(code)s necesita las etiquetas fiscales.', code=line.code))
        # References between lines: editing one line can break the form
        self.form_id._check_lines()

    def _get_computation_order(self):
        """Value lines sorted so that every formula comes after the lines it uses."""
        lines = self.filtered(lambda line: not line.display_type)
        by_code = {line.code: line for line in lines}
        ordered, visiting, done = [], set(), set()

        def visit(line):
            if line.code in done:
                return
            if line.code in visiting:
                raise ValidationError(self.env._('La fórmula del renglón %(code)s es circular.', code=line.code))
            visiting.add(line.code)
            for code in line._get_dependencies():
                if code in by_code and code != line.code:
                    visit(by_code[code])
            visiting.discard(line.code)
            done.add(line.code)
            ordered.append(line)

        for line in lines:
            visit(line)
        return self.browse([line.id for line in ordered])

    def _get_dependencies(self):
        """Codes of the lines this line needs computed first."""
        self.ensure_one()
        form = self.form_id
        if self.compute_method == 'formula':
            return formula_codes(self.formula)
        if self.compute_method != 'system':
            return []
        if self.system_key in ('penalty', 'interest'):
            return [code for code in (form.penalty_base_code, form.income_base_code) if code]
        if self.system_key == 'ica_tax_by_activity':
            return [form.ica_taxable_code]
        if self.system_key in ('ica_ads', 'ica_advance'):
            return [form.ica_tax_code]
        if self.system_key == 'ica_bomberil':
            ads = form.line_ids.filtered(lambda line: line.system_key == 'ica_ads').mapped('code')
            return [form.ica_tax_code, form.ica_taxable_code] + ads
        return []

    def _parse_account_codes(self, codes=None):
        """(included prefixes, excluded prefixes) from a comma separated list."""
        included, excluded = [], []
        for prefix in (codes if codes is not None else self.account_codes or '').split(','):
            prefix = prefix.strip()
            if prefix.startswith('-'):
                excluded.append(prefix[1:].strip())
            elif prefix:
                included.append(prefix)
        return included, excluded

    def _round(self, amount):
        # Half up, as the authorities round: 2.500 -> 3.000 (Python's round() would give 2.000)
        if self.rounding == 'thousand':
            return float_round(amount, precision_rounding=1000)
        if self.rounding == 'unit':
            return float_round(amount, precision_rounding=1)
        return amount
