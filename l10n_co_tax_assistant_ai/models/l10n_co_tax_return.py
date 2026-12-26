# -*- coding: utf-8 -*-
"""
Tax return of a period: one value per line of the form in force, computed from the posted
journal items (see l10n_co_tax_return_compute.py), with its controls against the tax
accounts, its lifecycle and the filing data. An approved return is frozen; regenerating it
creates a new version and keeps the old one.
"""
import calendar
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from .l10n_co_tax_form import COMPUTE_METHODS, FORM_TYPES, MUNICIPAL_FORM_TYPES
from .l10n_co_tax_year import PERIOD_MONTHS, PERIODICITIES

STATES = [
    ('draft', 'Borrador'),
    ('review', 'En revisión'),
    ('approved', 'Aprobada'),
    ('filed', 'Presentada'),
    ('outdated', 'Desactualizada'),
]
PERIOD_NAMES = {
    'monthly': ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto', 'Septiembre',
                'Octubre', 'Noviembre', 'Diciembre'],
    'bimonthly': ['Ene-Feb', 'Mar-Abr', 'May-Jun', 'Jul-Ago', 'Sep-Oct', 'Nov-Dic'],
    'four_monthly': ['Ene-Abr', 'May-Ago', 'Sep-Dic'],
    'annual': ['Anual'],
}


def period_dates(year, periodicity, period):
    months = PERIOD_MONTHS[periodicity]
    first_month = (period - 1) * months + 1
    last_month = first_month + months - 1
    return date(year, first_month, 1), date(year, last_month, calendar.monthrange(year, last_month)[1])


class L10nCoTaxReturn(models.Model):
    _name = 'l10n_co.tax.return'
    _description = 'Declaración tributaria'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'date_from desc, form_type, id desc'
    _check_company_auto = True

    name = fields.Char('Declaración', compute='_compute_name', store=True)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company, index=True)
    form_type = fields.Selection(FORM_TYPES, 'Tipo', required=True, tracking=True)
    city_id = fields.Many2one('res.city', 'Municipio', tracking=True, help='Solo para ICA y ReteICA.')
    is_municipal = fields.Boolean(compute='_compute_is_municipal')
    year = fields.Integer('Año gravable', required=True, default=lambda self: fields.Date.context_today(self).year)
    periodicity = fields.Selection(PERIODICITIES, 'Periodicidad', required=True, default='monthly')
    period = fields.Integer('Periodo', required=True, default=1)
    period_name = fields.Char('Periodo ', compute='_compute_name', store=True)
    date_from = fields.Date('Desde', compute='_compute_dates', store=True)
    date_to = fields.Date('Hasta', compute='_compute_dates', store=True)
    form_id = fields.Many2one('l10n_co.tax.form', 'Formulario', readonly=True, check_company=False)
    municipality_id = fields.Many2one('l10n_co.tax.municipality', 'Configuración del municipio', readonly=True)
    state = fields.Selection(STATES, 'Estado', default='draft', required=True, tracking=True, copy=False)
    version = fields.Integer('Versión', default=1, copy=False, readonly=True)
    previous_version_id = fields.Many2one('l10n_co.tax.return', 'Versión anterior', readonly=True, copy=False)
    superseded = fields.Boolean('Reemplazada', readonly=True, copy=False,
                                help='Hay una versión más reciente de esta declaración.')
    line_ids = fields.One2many('l10n_co.tax.return.line', 'return_id', 'Renglones', copy=False)
    control_ids = fields.One2many('l10n_co.tax.return.control', 'return_id', 'Controles contables', copy=False)
    activity_ids_ica = fields.One2many('l10n_co.tax.return.activity', 'return_id', 'Actividades ICA', copy=False)
    warning_ids = fields.One2many('l10n_co.tax.return.warning', 'return_id', 'Avisos', copy=False)
    computed_at = fields.Datetime('Calculada el', readonly=True, copy=False)
    computed_by = fields.Many2one('res.users', 'Calculada por', readonly=True, copy=False)
    fingerprint = fields.Char(readonly=True, copy=False, help='Huella de los apuntes del periodo al calcular.')
    books_changed = fields.Boolean(
        'Cambió la contabilidad', readonly=True, copy=False,
        help='Los apuntes del periodo cambiaron después de aprobar o presentar la declaración.')

    # ── Vencimiento, sanción e intereses ─────────────────────────────────
    due_date = fields.Date('Vence', compute='_compute_due_date', store=True, readonly=False)
    filing_date = fields.Date(
        'Fecha de presentación', copy=False,
        help='Fecha en que se presenta (o se presentará). Si es posterior al vencimiento, se liquida la sanción '
             'por extemporaneidad.')
    payment_date = fields.Date('Fecha de pago', copy=False, help='Para liquidar los intereses moratorios.')
    penalty_amount = fields.Float('Sanción', readonly=True, digits=(16, 0), copy=False)
    penalty_detail = fields.Text('Cálculo de la sanción', readonly=True, copy=False)
    interest_amount = fields.Float('Intereses moratorios', readonly=True, digits=(16, 0), copy=False)
    interest_detail = fields.Text('Cálculo de los intereses', readonly=True, copy=False)
    previous_return_id = fields.Many2one(
        'l10n_co.tax.return', 'Declaración anterior', copy=False,
        help='Declaración presentada de donde sale el saldo a favor (o el anticipo) del periodo anterior.')
    previous_balance = fields.Float('Saldo a favor anterior', readonly=True, digits=(16, 0), copy=False)

    # ── Totales ──────────────────────────────────────────────────────────
    amount_to_pay = fields.Float('Total a pagar', compute='_compute_totals', store=True, digits=(16, 0))
    amount_in_favor = fields.Float('Saldo a favor', compute='_compute_totals', store=True, digits=(16, 0))
    control_error_count = fields.Integer('Descuadres', compute='_compute_control_error_count', store=True)
    control_override = fields.Text(
        'Justificación de los descuadres', copy=False, tracking=True,
        help='Obligatoria para aprobar una declaración con controles en rojo.')

    # ── Prorrateo de IVA (art. 490 E.T.) ─────────────────────────────────
    prorate_percent = fields.Float('Porcentaje descontable (%)', readonly=True, digits=(16, 4), copy=False)
    prorate_numerator = fields.Float('Ingresos gravados y exentos', readonly=True, digits=(16, 0), copy=False)
    prorate_denominator = fields.Float('Ingresos totales', readonly=True, digits=(16, 0), copy=False)
    prorate_common_vat = fields.Float('IVA común', readonly=True, digits=(16, 0), copy=False)
    prorate_direct_taxable_vat = fields.Float('IVA directo a gravadas', readonly=True, digits=(16, 0), copy=False)
    prorate_direct_excluded_vat = fields.Float('IVA directo a excluidas', readonly=True, digits=(16, 0), copy=False)
    prorate_non_deductible = fields.Float('IVA no descontable', readonly=True, digits=(16, 0), copy=False)
    prorate_move_id = fields.Many2one('account.move', 'Asiento de prorrateo', readonly=True, copy=False)
    prorate_booked_move_id = fields.Many2one(
        'account.move', 'Prorrateo ya contabilizado en', copy=False, tracking=True,
        domain="[('state', '=', 'posted'), ('company_id', '=', company_id)]",
        help='Si la compañía ya registró el IVA no descontable en otro asiento (por ejemplo, en el cierre de IVA), '
             'indíquelo aquí: el prorrateo calculado se aplica a los renglones del IVA descontable sin proponer '
             'otro asiento, y se compara con el gasto que registra ese asiento.')
    prorate_booked_amount = fields.Float(
        'Gasto registrado en ese asiento', readonly=True, digits=(16, 0), copy=False,
        help='Movimiento del asiento indicado en la cuenta de costo o gasto del ajuste de la configuración.')

    # ── Presentación ─────────────────────────────────────────────────────
    approved_by = fields.Many2one('res.users', 'Aprobada por', readonly=True, copy=False)
    approved_at = fields.Datetime('Aprobada el', readonly=True, copy=False)
    official_number = fields.Char('Número de formulario', copy=False, tracking=True)
    official_pdf = fields.Binary('Formulario oficial (PDF)', attachment=True, copy=False)
    official_pdf_name = fields.Char(copy=False)
    filed_by = fields.Many2one('res.users', 'Marcada presentada por', readonly=True, copy=False)
    note = fields.Html('Notas')

    _version_uniq = models.UniqueIndex(
        '(company_id, form_type, COALESCE(city_id, 0), year, periodicity, period) WHERE (superseded IS NOT TRUE)',
        'Ya existe una declaración vigente de ese tipo y periodo. Ábrala o cree una versión nueva desde ella.')

    @api.depends('form_type', 'year', 'period', 'periodicity', 'city_id', 'version')
    def _compute_name(self):
        forms = dict(FORM_TYPES)
        for tax_return in self:
            names = PERIOD_NAMES.get(tax_return.periodicity) or []
            period = names[tax_return.period - 1] if 0 < tax_return.period <= len(names) else str(tax_return.period)
            tax_return.period_name = '%s %s' % (period, tax_return.year)
            name = '%s · %s' % (forms.get(tax_return.form_type, ''), tax_return.period_name)
            if tax_return.city_id:
                name += ' · %s' % tax_return.city_id.name
            if tax_return.version > 1:
                name += _(' (v%s)', tax_return.version)
            tax_return.name = name

    @api.depends('form_type')
    def _compute_is_municipal(self):
        for tax_return in self:
            tax_return.is_municipal = tax_return.form_type in MUNICIPAL_FORM_TYPES

    @api.depends('year', 'periodicity', 'period')
    def _compute_dates(self):
        for tax_return in self:
            if tax_return.year and tax_return.periodicity and \
                    1 <= tax_return.period <= 12 // PERIOD_MONTHS[tax_return.periodicity]:
                tax_return.date_from, tax_return.date_to = period_dates(
                    tax_return.year, tax_return.periodicity, tax_return.period)
            else:
                tax_return.date_from = tax_return.date_to = False

    @api.depends('form_type', 'year', 'periodicity', 'period', 'city_id', 'company_id')
    def _compute_due_date(self):
        Due = self.env['l10n_co.tax.due.date']
        for tax_return in self:
            nit, _dv = tax_return._get_company_nit()
            tax_return.due_date = Due._get_due_date(
                tax_return.form_type, tax_return.year, tax_return.periodicity, tax_return.period,
                nit, tax_return.city_id if tax_return.is_municipal else None) if tax_return.form_type else False

    def _get_company_nit(self):
        """(NIT without check digit, check digit) of the company.

        The localization stores the NIT in the VAT field and the check digit apart
        (l10n_co_verification_code); a VAT written as "NIT-DV" is also accepted.
        """
        partner = self.company_id.partner_id
        vat = (partner.vat or self.company_id.vat or '').strip()
        nit, dv = (vat.split('-', 1) + [''])[:2] if '-' in vat else (vat, '')
        nit = ''.join(ch for ch in nit if ch.isdigit())
        if not dv and 'l10n_co_verification_code' in partner._fields:
            dv = partner.l10n_co_verification_code or ''
        if not dv and nit and hasattr(partner, '_get_verification_code'):
            code = partner._get_verification_code(nit)
            dv = '' if code is False else str(code)
        return nit, str(dv or '')

    @api.depends('line_ids.amount', 'form_id')
    def _compute_totals(self):
        for tax_return in self:
            values = {line.code: line.amount for line in tax_return.line_ids if line.code}
            tax_return.amount_to_pay = values.get(tax_return.form_id.payment_line_code or '', 0.0)
            tax_return.amount_in_favor = values.get(tax_return.form_id.favor_line_code or '', 0.0)

    @api.depends('control_ids.state')
    def _compute_control_error_count(self):
        for tax_return in self:
            tax_return.control_error_count = len(tax_return.control_ids.filtered(lambda control: control.state == 'error'))

    @api.constrains('form_type', 'city_id', 'period', 'periodicity')
    def _check_period(self):
        for tax_return in self:
            if tax_return.form_type in MUNICIPAL_FORM_TYPES and not tax_return.city_id:
                raise ValidationError(_('Las declaraciones de ICA y ReteICA necesitan el municipio.'))
            if not 1 <= tax_return.period <= 12 // PERIOD_MONTHS[tax_return.periodicity]:
                raise ValidationError(_('El periodo %(period)s no existe en esa periodicidad.', period=tax_return.period))
            if tax_return.form_type == 'f350' and tax_return.periodicity != 'monthly':
                raise ValidationError(_('La declaración de retención en la fuente es mensual.'))

    @api.onchange('form_type', 'city_id', 'company_id')
    def _onchange_form_type(self):
        """Periodicity proposed from the configuration of the company and of the municipality."""
        if not self.form_type:
            return
        if self.form_type == 'f350':
            self.periodicity = 'monthly'
            return
        config = self.env['l10n_co.tax.config']._get_config(self.company_id)
        if self.form_type == 'f300':
            self.periodicity = config.iva_periodicity or 'bimonthly'
            return
        if self.city_id:
            self.periodicity = self._get_municipal_periodicity(config) or self.periodicity

    def _get_municipal_periodicity(self, config):
        city_config = config.city_ids.filtered(lambda line: line.city_id == self.city_id)[:1]
        reteica = self.form_type in ('reteica_bogota', 'reteica_municipal')
        periodicity = city_config.reteica_periodicity if reteica else city_config.ica_periodicity
        if periodicity:
            return periodicity
        municipality = self.env['l10n_co.tax.municipality']._get_municipality(
            self.city_id, fields.Date.context_today(self), self.company_id)
        return municipality.reteica_periodicity if reteica else municipality.ica_periodicity

    # ── Estados ──────────────────────────────────────────────────────────

    def _check_state(self, *states):
        for tax_return in self:
            if tax_return.state not in states:
                raise UserError(_('La declaración %(name)s está %(state)s: la acción no aplica.',
                                  name=tax_return.name, state=dict(STATES)[tax_return.state].lower()))
            if tax_return.superseded:
                raise UserError(_('%s ya tiene una versión más reciente.', tax_return.name))

    def action_compute(self):
        self._check_state('draft', 'review')
        self._compute_return()
        return True

    def action_submit_review(self):
        self._check_state('draft')
        if not self.line_ids:
            raise UserError(_('Calcule la declaración antes de enviarla a revisión.'))
        self.state = 'review'

    def action_back_to_draft(self):
        self._check_state('review', 'outdated')
        self.write({'state': 'draft', 'approved_by': False, 'approved_at': False})

    def action_approve(self):
        self._check_state('review')
        if not self.env.user.has_group('l10n_co_tax_assistant_ai.group_tax_return_approver'):
            raise UserError(_('Solo un aprobador de declaraciones (contador o revisor fiscal) puede aprobar.'))
        for tax_return in self:
            blocking = tax_return._get_approval_blockers()
            if blocking:
                raise UserError(_('No se puede aprobar %(name)s:\n%(reasons)s',
                                  name=tax_return.name, reasons='\n'.join('• ' + reason for reason in blocking)))
        self.write({'state': 'approved', 'approved_by': self.env.user.id, 'approved_at': fields.Datetime.now(),
                    'books_changed': False})

    def _get_approval_blockers(self):
        """Reasons that keep the return from being approved (extended by the AI review)."""
        self.ensure_one()
        reasons = []
        if self.control_error_count and not (self.control_override or '').strip():
            reasons.append(_('%s control(es) contable(s) no cuadran: corrija la contabilidad o justifique la diferencia.',
                             self.control_error_count))
        if self._compute_fingerprint() != self.fingerprint:
            reasons.append(_('La contabilidad del periodo cambió después del cálculo: vuelva a calcular.'))
        return reasons

    def action_open_mark_filed(self):
        self._check_state('approved')
        return {
            'type': 'ir.actions.act_window', 'name': _('Marcar como presentada'),
            'res_model': 'l10n_co.tax.return.filing.wizard', 'view_mode': 'form', 'target': 'new',
            'context': {'default_return_id': self.id, 'default_filing_date': self.filing_date or fields.Date.context_today(self)},
        }

    def action_new_version(self):
        """Regenerate an approved, filed or outdated return: a new version, the old one is kept."""
        self.ensure_one()
        self._check_state('approved', 'filed', 'outdated')
        self.superseded = True
        # Out of the unique index before the new version is inserted
        self.flush_recordset(['superseded'])
        new = self.copy({'version': self.version + 1, 'previous_version_id': self.id, 'state': 'draft',
                         'previous_return_id': self.previous_return_id.id})
        new._compute_return()
        self.message_post(body=_('Se creó la versión %(version)s: %(name)s', version=new.version, name=new._get_html_link()))
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': new.id, 'view_mode': 'form'}

    def write(self, vals):
        frozen = self.filtered(lambda tax_return: tax_return.state in ('approved', 'filed'))
        allowed = {'state', 'books_changed', 'superseded', 'official_number', 'official_pdf', 'official_pdf_name',
                   'filing_date', 'payment_date', 'filed_by', 'note', 'activity_ids', 'message_main_attachment_id'}
        if frozen and not self.env.context.get('l10n_co_tax_force_write') and set(vals) - allowed:
            raise UserError(_('Una declaración aprobada o presentada no se modifica: cree una versión nueva.'))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_approved(self):
        if any(tax_return.state in ('approved', 'filed') for tax_return in self):
            raise UserError(_('No se puede borrar una declaración aprobada o presentada.'))

    # ── Detección de cambios ─────────────────────────────────────────────

    def _compute_fingerprint(self):
        """Hash of the posted journal items of the period: any change in them changes it."""
        self.ensure_one()
        self.env['account.move.line'].flush_model(['balance', 'tax_line_id', 'parent_state', 'date', 'partner_id', 'account_id'])
        self.env.cr.execute("""
            SELECT md5(COALESCE(string_agg(
                       id || ':' || balance || ':' || COALESCE(tax_line_id, 0) || ':' || account_id
                       || ':' || COALESCE(partner_id, 0), ',' ORDER BY id), ''))
              FROM account_move_line
             WHERE company_id = %s AND parent_state = 'posted' AND date BETWEEN %s AND %s
        """, (self.company_id.id, self.date_from, self.date_to))
        return self.env.cr.fetchone()[0]

    def action_check_books(self):
        """Flag approved or filed returns whose period changed in the books (CA-07)."""
        for tax_return in self.filtered(lambda r: r.state in ('approved', 'filed') and not r.superseded):
            if tax_return._compute_fingerprint() == tax_return.fingerprint:
                continue
            if tax_return.books_changed:
                continue
            values = {'books_changed': True}
            if tax_return.state == 'approved':
                values['state'] = 'outdated'
            tax_return.with_context(l10n_co_tax_force_write=True).write(values)
            config = self.env['l10n_co.tax.config']._get_config(tax_return.company_id)
            user = config._get_review_user() if config else self.env.user
            tax_return.activity_schedule(
                'mail.mail_activity_data_todo', user_id=user.id,
                summary=_('La contabilidad del periodo cambió'),
                note=_('Cambiaron apuntes del periodo de %s después de aprobarla o presentarla. Revise si hace falta '
                       'una versión nueva (o una corrección, si ya se presentó).', tax_return.name))
        return True

    @api.model
    def _cron_check_books(self):
        self.search([('state', 'in', ('approved', 'filed')), ('superseded', '=', False), ('books_changed', '=', False)]).action_check_books()


class L10nCoTaxReturnLine(models.Model):
    _name = 'l10n_co.tax.return.line'
    _description = 'Renglón de la declaración'
    _order = 'return_id, sequence, id'

    return_id = fields.Many2one('l10n_co.tax.return', 'Declaración', required=True, ondelete='cascade', index=True)
    form_line_id = fields.Many2one('l10n_co.tax.form.line', 'Renglón del formulario', ondelete='set null')
    sequence = fields.Integer()
    display_type = fields.Selection([('section', 'Sección')])
    code = fields.Char('Renglón')
    name = fields.Char('Concepto')
    section = fields.Char('Sección')
    compute_method = fields.Selection(COMPUTE_METHODS, 'Cálculo')
    amount = fields.Float('Valor', digits=(16, 0))
    amount_unrounded = fields.Float('Valor sin redondear', digits=(16, 2))
    amount_manual = fields.Float('Valor digitado', digits=(16, 0), help='Para los renglones que no salen de la contabilidad.')
    amount_corrected = fields.Float(
        'Valor con correcciones', digits=(16, 0),
        help='Cuánto daría el renglón si se aceptan las observaciones del anexo.')
    move_line_ids = fields.Many2many('account.move.line', string='Apuntes')
    move_line_count = fields.Integer('Apuntes ', compute='_compute_move_line_count')
    explanation = fields.Text('Cómo se calculó')
    is_auxiliary = fields.Boolean('Auxiliar', help='Renglón interno que suma en otro renglón del formulario.')

    @api.depends('move_line_ids')
    def _compute_move_line_count(self):
        for line in self:
            line.move_line_count = len(line.move_line_ids)

    def write(self, vals):
        if 'amount_manual' in vals:
            if self.return_id.filtered(lambda tax_return: tax_return.state not in ('draft', 'review')):
                raise UserError(_('Una declaración aprobada o presentada no se modifica: cree una versión nueva.'))
            if self.filtered(lambda line: line.compute_method != 'manual'):
                raise UserError(_('Solo los renglones digitados se pueden modificar a mano.'))
        res = super().write(vals)
        if 'amount_manual' in vals and not self.env.context.get('l10n_co_tax_computing'):
            self.return_id._compute_return(keep_manual=True)
        return res

    def action_open_move_lines(self):
        """Drill-down: line → third parties → documents → journal items (CA-02)."""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Renglón %(code)s · %(name)s', code=self.code, name=self.name),
            'res_model': 'account.move.line',
            'view_mode': 'list,pivot,form',
            'domain': [('id', 'in', self.move_line_ids.ids)],
            'context': {'search_default_group_by_partner': 1, 'create': False, 'expand': True},
        }


class L10nCoTaxReturnControl(models.Model):
    _name = 'l10n_co.tax.return.control'
    _description = 'Control contable de la declaración'
    _order = 'return_id, id'

    return_id = fields.Many2one('l10n_co.tax.return', 'Declaración', required=True, ondelete='cascade', index=True)
    name = fields.Char('Control', required=True)
    account_codes = fields.Char('Cuentas')
    declared_amount = fields.Float('Declarado', digits=(16, 0))
    books_amount = fields.Float('Contabilidad', digits=(16, 0))
    difference = fields.Float('Diferencia', digits=(16, 0))
    state = fields.Selection([('ok', 'Cuadra'), ('error', 'No cuadra')], 'Estado', required=True)
    move_line_ids = fields.Many2many('account.move.line', string='Apuntes que explican la diferencia')
    explanation = fields.Text('Explicación')

    def action_open_move_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': self.name, 'res_model': 'account.move.line',
            'view_mode': 'list,form', 'domain': [('id', 'in', self.move_line_ids.ids)], 'context': {'create': False},
        }


class L10nCoTaxReturnActivity(models.Model):
    _name = 'l10n_co.tax.return.activity'
    _description = 'Liquidación del ICA por actividad'
    _order = 'return_id, income desc'

    return_id = fields.Many2one('l10n_co.tax.return', 'Declaración', required=True, ondelete='cascade', index=True)
    classification_id = fields.Many2one('res.partner.classification', 'CIIU')
    income = fields.Float('Ingresos gravables', digits=(16, 0))
    rate_per_mil = fields.Float('Tarifa (por mil)', digits=(16, 3))
    tax = fields.Float('Impuesto', digits=(16, 0))
    source = fields.Char('Fuente de la tarifa')


class L10nCoTaxReturnWarning(models.Model):
    _name = 'l10n_co.tax.return.warning'
    _description = 'Aviso del cálculo'
    _order = 'return_id, id'

    return_id = fields.Many2one('l10n_co.tax.return', 'Declaración', required=True, ondelete='cascade', index=True)
    severity = fields.Selection([('critical', 'Crítico'), ('warning', 'Advertencia'), ('info', 'Informativo')],
                                'Severidad', required=True, default='warning')
    message = fields.Text('Aviso', required=True)
    move_line_ids = fields.Many2many('account.move.line', string='Apuntes')

    def action_open_move_lines(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window', 'name': _('Apuntes del aviso'), 'res_model': 'account.move.line',
            'view_mode': 'list,form', 'domain': [('id', 'in', self.move_line_ids.ids)], 'context': {'create': False},
        }
