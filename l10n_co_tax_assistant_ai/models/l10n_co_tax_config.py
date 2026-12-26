# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .l10n_co_tax_form import FORM_TYPES, MUNICIPAL_FORM_TYPES
from .l10n_co_tax_municipality import ICA_PERIODICITIES


class L10nCoTaxConfig(models.Model):
    _name = 'l10n_co.tax.config'
    _description = 'Configuración del asistente de impuestos'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _rec_name = 'company_id'
    _check_company_auto = True

    _company_uniq = models.Constraint(
        'UNIQUE(company_id)', 'Solo puede haber una configuración del asistente por compañía.')

    company_id = fields.Many2one(
        'res.company', 'Compañía', required=True, ondelete='cascade', default=lambda self: self.env.company)
    enabled = fields.Boolean('Activo', tracking=True, help='Mientras esté apagado no corren las declaraciones programadas.')
    user_id = fields.Many2one(
        'res.users', 'Usuario responsable', required=True, domain=[('share', '=', False)], tracking=True,
        help='Las corridas programadas se ejecutan con los permisos de este usuario, que debe ser '
             'administrador de contabilidad de la compañía.')
    review_user_id = fields.Many2one(
        'res.users', 'Revisor', domain=[('share', '=', False)],
        help='Recibe las actividades de revisión. Si está vacío, las recibe el usuario responsable.')

    # ── Agente IA ────────────────────────────────────────────────────────
    confidence_threshold = fields.Float(
        'Umbral de confianza', default=0.8,
        help='Entre 0 y 1. Por debajo, una observación queda como Advertencia aunque cambie el '
             'valor a declarar, con la nota "baja confianza".')
    token_limit_return = fields.Integer(
        'Límite de tokens por declaración', default=2000000,
        help='Al llegar al límite, la declaración se termina de calcular sin la revisión de IA y lo dice. 0: sin límite.')
    token_limit_month = fields.Integer('Límite de tokens por mes', default=20000000, help='0: sin límite.')
    pseudonymize_vat = fields.Boolean(
        'Seudonimizar el NIT', help='El NIT del tercero no se envía a la IA; se reemplaza por un código interno.')
    knowledge_base = fields.Html(
        'Criterios tributarios de la compañía',
        help='Criterios internos que el agente tiene en cuenta al revisar los conceptos. '
             'La parametrización de Odoo prevalece sobre este texto.')

    # ── Declaraciones ────────────────────────────────────────────────────
    iva_periodicity = fields.Selection(
        [('bimonthly', 'Bimestral'), ('four_monthly', 'Cuatrimestral')], 'Periodicidad del IVA',
        default='bimonthly', required=True, tracking=True,
        help='Art. 600 E.T.: bimestral para grandes contribuyentes y para quienes tuvieron ingresos '
             'brutos del año anterior iguales o superiores a 92.000 UVT; cuatrimestral para los demás.')
    city_ids = fields.One2many('l10n_co.tax.config.city', 'config_id', 'Municipios', copy=True)
    ica_income_account_codes = fields.Char(
        'Cuentas de ingresos para ICA', default='4, -4175',
        help='Prefijos de las cuentas de ingresos ordinarios y extraordinarios; con "-" se excluyen (devoluciones).')
    vat_exempt_account_ids = fields.Many2many(
        'account.account', 'l10n_co_tax_config_vat_exempt_account_rel', 'config_id', 'account_id',
        'Cuentas de ingresos exentos', check_company=True,
        help='Los apuntes de estas cuentas sin impuesto de IVA (diferencia en cambio, ajustes, ingresos por asiento '
             'manual) van al renglón 35 del F300. También las ventas de estas cuentas facturadas con otro impuesto '
             'del 0 % (excluido o no gravado): la cuenta prevalece. Las ventas con IVA siguen en su renglón.')
    vat_excluded_account_ids = fields.Many2many(
        'account.account', 'l10n_co_tax_config_vat_excluded_account_rel', 'config_id', 'account_id',
        'Cuentas de ingresos excluidos', check_company=True,
        help='Los apuntes de estas cuentas sin impuesto de IVA van al renglón 39 del F300. También las ventas de '
             'estas cuentas facturadas con otro impuesto del 0 % (exento o no gravado): la cuenta prevalece.')
    vat_not_taxed_account_ids = fields.Many2many(
        'account.account', 'l10n_co_tax_config_vat_not_taxed_account_rel', 'config_id', 'account_id',
        'Cuentas de ingresos no gravados', check_company=True,
        help='Los apuntes de estas cuentas sin impuesto de IVA (p. ej. diferencia en cambio) van al renglón 40 del '
             'F300. También las ventas de estas cuentas facturadas con otro impuesto del 0 % (exento o excluido): '
             'la cuenta prevalece.')
    ciiu_activity_ids = fields.One2many(
        'l10n_co.tax.config.activity', 'config_id', 'Actividades CIIU por cuentas de ingreso', copy=True,
        help='Si la compañía tiene varias actividades, a cuál va cada cuenta de ingreso. Vacío: todos los ingresos van '
             'a la actividad principal del RUT.')
    schedule_ids = fields.One2many('l10n_co.tax.schedule', 'config_id', 'Programación', copy=True)
    control_tolerance = fields.Float(
        'Tolerancia de los cuadres', default=1000.0,
        help='Diferencia en pesos que se acepta entre un renglón y su cuenta de control (por el redondeo a miles).')

    # ── Prorrateo de IVA (art. 490 E.T.) ─────────────────────────────────
    prorate_enabled = fields.Boolean(
        'Prorratear el IVA', tracking=True,
        help='Actívelo si la compañía tiene a la vez ingresos gravados o exentos e ingresos excluidos o no gravados.')
    prorate_numerator_account_ids = fields.Many2many(
        'account.account', 'l10n_co_tax_config_prorate_num_rel', 'config_id', 'account_id',
        'Ingresos gravados y exentos', check_company=True,
        help='Cuentas de ingreso que entran en el numerador del porcentaje.')
    prorate_denominator_account_ids = fields.Many2many(
        'account.account', 'l10n_co_tax_config_prorate_den_rel', 'config_id', 'account_id',
        'Ingresos totales', check_company=True,
        help='Cuentas de ingreso que entran en el denominador. Hay doctrina en ambos sentidos sobre '
             'los ingresos financieros y no operacionales: el contador decide.')
    prorate_method = fields.Selection(
        [('tag', 'Etiqueta fiscal del impuesto'), ('analytic', 'Cuenta analítica')],
        'Clasificar compras por', default='analytic')
    prorate_taxable_tag_ids = fields.Many2many(
        'account.account.tag', 'l10n_co_tax_config_prorate_taxable_tag_rel', 'config_id', 'tag_id',
        'Etiquetas: directas a gravadas', domain=[('applicability', '=', 'taxes')])
    prorate_excluded_tag_ids = fields.Many2many(
        'account.account.tag', 'l10n_co_tax_config_prorate_excluded_tag_rel', 'config_id', 'tag_id',
        'Etiquetas: directas a excluidas', domain=[('applicability', '=', 'taxes')])
    prorate_taxable_analytic_ids = fields.Many2many(
        'account.analytic.account', 'l10n_co_tax_config_prorate_taxable_analytic_rel', 'config_id', 'analytic_id',
        'Analíticas: directas a gravadas')
    prorate_excluded_analytic_ids = fields.Many2many(
        'account.analytic.account', 'l10n_co_tax_config_prorate_excluded_analytic_rel', 'config_id', 'analytic_id',
        'Analíticas: directas a excluidas')
    prorate_journal_id = fields.Many2one(
        'account.journal', 'Diario del ajuste', check_company=True, domain=[('type', '=', 'general')])
    prorate_expense_account_id = fields.Many2one(
        'account.account', 'Cuenta de costo o gasto del ajuste', check_company=True,
        help='Se usa cuando la línea de compra no tiene una cuenta de costo o gasto propia.')

    @api.constrains('user_id', 'company_id')
    def _check_user_id(self):
        for config in self:
            if not config.user_id.has_group('account.group_account_manager'):
                raise ValidationError(_('El usuario responsable debe ser administrador de contabilidad.'))
            if config.company_id not in config.user_id.company_ids:
                raise ValidationError(_('El usuario responsable debe tener acceso a la compañía %s.', config.company_id.name))

    @api.constrains('vat_exempt_account_ids', 'vat_excluded_account_ids', 'vat_not_taxed_account_ids')
    def _check_vat_untaxed_accounts(self):
        for config in self:
            repeated = (config.vat_exempt_account_ids & config.vat_excluded_account_ids) \
                | (config.vat_exempt_account_ids & config.vat_not_taxed_account_ids) \
                | (config.vat_excluded_account_ids & config.vat_not_taxed_account_ids)
            if repeated:
                raise ValidationError(_(
                    'Una cuenta solo puede estar en una lista de ingresos sin IVA (exentos, excluidos o no gravados): %s',
                    ', '.join(repeated.mapped('display_name'))))

    @api.constrains('confidence_threshold', 'token_limit_return', 'token_limit_month')
    def _check_limits(self):
        for config in self:
            if not 0 <= config.confidence_threshold <= 1:
                raise ValidationError(_('El umbral de confianza debe estar entre 0 y 1.'))
            if config.token_limit_return < 0 or config.token_limit_month < 0:
                raise ValidationError(_('Los límites de tokens no pueden ser negativos.'))

    @api.model
    def _get_config(self, company=None, raise_if_missing=False):
        config = self.sudo().search([('company_id', '=', (company or self.env.company).id)], limit=1)
        if not config and raise_if_missing:
            raise ValidationError(_(
                'Falta la configuración del asistente de impuestos para %s.', (company or self.env.company).name))
        return config

    def _get_review_user(self):
        self.ensure_one()
        return self.review_user_id or self.user_id or self.env.user


class L10nCoTaxConfigCity(models.Model):
    _name = 'l10n_co.tax.config.city'
    _description = 'Municipio donde declara la compañía'
    _order = 'config_id, city_id'

    config_id = fields.Many2one('l10n_co.tax.config', 'Configuración', required=True, ondelete='cascade', index=True)
    city_id = fields.Many2one('res.city', 'Municipio', required=True)
    declare_ica = fields.Boolean('Declara ICA', default=True)
    declare_reteica = fields.Boolean('Declara ReteICA', default=True, help='Si la compañía es agente de retención de ICA en el municipio.')
    ica_periodicity = fields.Selection(
        ICA_PERIODICITIES, 'Periodicidad del ICA',
        help='Vacío: la que diga la configuración del municipio.')
    reteica_periodicity = fields.Selection(ICA_PERIODICITIES, 'Periodicidad de ReteICA')
    declare_ads = fields.Boolean('Avisos y tableros', help='Si la compañía tiene avisos y tableros en el municipio.')
    declare_bomberil = fields.Boolean('Sobretasa bomberil', default=True)
    calculate_advance = fields.Boolean('Liquida anticipo')

    _city_uniq = models.Constraint('UNIQUE(config_id, city_id)', 'El municipio ya está en la configuración.')


class L10nCoTaxConfigActivity(models.Model):
    _name = 'l10n_co.tax.config.activity'
    _description = 'Actividad CIIU de las cuentas de ingreso'
    _order = 'config_id, id'

    config_id = fields.Many2one('l10n_co.tax.config', 'Configuración', required=True, ondelete='cascade', index=True)
    classification_id = fields.Many2one('res.partner.classification', 'CIIU', required=True)
    account_codes = fields.Char('Cuentas de ingreso', required=True, help='Prefijos separados por coma.')


class L10nCoTaxSchedule(models.Model):
    _name = 'l10n_co.tax.schedule'
    _description = 'Programación de una declaración'
    _order = 'config_id, form_type'

    config_id = fields.Many2one('l10n_co.tax.config', 'Configuración', required=True, ondelete='cascade', index=True)
    company_id = fields.Many2one(related='config_id.company_id', store=True)
    active = fields.Boolean('Activa', default=True)
    form_type = fields.Selection(FORM_TYPES, 'Declaración', required=True)
    city_id = fields.Many2one('res.city', 'Municipio', help='Solo para ICA y ReteICA.')
    trigger = fields.Selection(
        [('day', 'Día fijo del mes'), ('before_due', 'Días antes del vencimiento')],
        'Cuándo corre', required=True, default='day')
    day_of_month = fields.Integer('Día del mes', default=3)
    days_before = fields.Integer('Días antes del vencimiento', default=5)
    user_id = fields.Many2one('res.users', 'Usuario que recibe el aviso', domain=[('share', '=', False)])
    last_run = fields.Datetime('Última corrida', readonly=True)

    @api.constrains('form_type', 'city_id', 'day_of_month', 'days_before')
    def _check_values(self):
        for schedule in self:
            if schedule.form_type in MUNICIPAL_FORM_TYPES and not schedule.city_id:
                raise ValidationError(_('La programación de ICA o ReteICA necesita el municipio.'))
            if not 1 <= schedule.day_of_month <= 28:
                raise ValidationError(_('El día del mes debe estar entre 1 y 28.'))
            if schedule.days_before < 0:
                raise ValidationError(_('Los días antes del vencimiento no pueden ser negativos.'))
