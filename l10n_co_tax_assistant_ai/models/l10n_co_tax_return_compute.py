# -*- coding: utf-8 -*-
"""
Deterministic computation of a tax return: every value comes from posted journal items
of the period (by accounting date, filtered by company), through the formula of each
line of the form in force. No AI here.

Signs: values are declared positive. Base lines of sale taxes are credits (income) and of
purchase taxes debits; tax lines are credits for what the company owes (generated VAT,
withholdings it practiced) and debits for what it can deduct (deductible VAT, withholdings
it suffered). Credit notes reverse the sign, so a line restricted to credit notes declares
the returns as a positive value.
"""
import math
from collections import defaultdict
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain

from .l10n_co_tax_form import evaluate_formula

# Concepts whose tax lines are debits in their normal direction
DEBIT_NATURE_KINDS = {'vat_deductible', 'vat_withholding_received', 'ica_withholding_received', 'withholding_received'}
# Refunds of withholdings: debits to the withholding account that reduce the return
REVERSAL_CONCEPTS = {'wh_excess', 'vat_wh_excess'}
REFUND_TYPES = ('out_refund', 'in_refund')
CASH_JOURNAL_TYPES = ('bank', 'cash')
# F300 income without a VAT tax (exchange difference, manual entries): system key -> accounts of the config
UNTAXED_INCOME_FIELDS = {
    'vat_untaxed_exempt': 'vat_exempt_account_ids',
    'vat_untaxed_excluded': 'vat_excluded_account_ids',
    'vat_untaxed_not_taxed': 'vat_not_taxed_account_ids',
}
VAT_KINDS = ('vat_generated', 'vat_base')
PURCHASE_VAT_KINDS = ('vat_deductible', 'vat_base')
# Concept of each of those lines: a sale with one of these 0 % taxes booked to an account of
# another line of the config is declared by the account (the config prevails over the 0 % tax)
UNTAXED_INCOME_CONCEPTS = {
    'vat_untaxed_exempt': 'vat_exempt',
    'vat_untaxed_excluded': 'vat_excluded',
    'vat_untaxed_not_taxed': 'vat_not_taxed',
}


class L10nCoTaxReturn(models.Model):
    _inherit = 'l10n_co.tax.return'

    def _compute_return(self, keep_manual=True):
        for tax_return in self:
            # Account codes are searched for the company of the return (codes are company dependent)
            tax_return.with_company(tax_return.company_id).with_context(l10n_co_tax_computing=True)._compute_one(keep_manual)

    def _compute_one(self, keep_manual):
        self.ensure_one()
        config = self.env['l10n_co.tax.config']._get_config(self.company_id)
        form = self.env['l10n_co.tax.form']._get_form(
            self.form_type, self.date_to, self.company_id, self.city_id if self.is_municipal else None)
        municipality = self.env['l10n_co.tax.municipality']
        if self.is_municipal:
            # Version in force at the start of the period: an annual filer keeps the rates of the year
            municipality = municipality._get_municipality(self.city_id, self.date_from, self.company_id)
            if not municipality:
                raise UserError(_('Falta la configuración de ICA y ReteICA de %s.', self.city_id.name))
        manual = {}
        source = self if self.line_ids else self.previous_version_id
        if keep_manual:
            manual = {line.code: line.amount_manual for line in source.line_ids if line.compute_method == 'manual'}
        self.line_ids.unlink()
        self.control_ids.unlink()
        self.activity_ids_ica.unlink()
        self.warning_ids.unlink()
        self.with_context(l10n_co_tax_force_write=True).write({'form_id': form.id, 'municipality_id': municipality.id})

        # Prorate already booked in another entry: applied to the deductible VAT lines of the form
        prorate_shares = {}
        if self._prorate_is_booked(config):
            prorate_shares = self._prorate_split(config)['shares']
        values, results = {}, {}
        for form_line in form.line_ids._get_computation_order():
            amount, move_lines, explanation = self._compute_form_line(form_line, values, manual, config, prorate_shares)
            amount *= int(form_line.sign)
            values[form_line.code] = form_line._round(amount)
            results[form_line.id] = (values[form_line.code], amount, move_lines, explanation)

        if not form.line_ids.filtered(lambda line: line.system_key == 'interest'):
            # Forms without an interest line (F350, F300): the interest goes in the off-books values
            self._compute_interest(form, values)

        line_commands = []
        for form_line in form.line_ids:
            vals = {
                'form_line_id': form_line.id, 'sequence': form_line.sequence, 'display_type': form_line.display_type,
                'code': form_line.code, 'name': form_line.name, 'section': form_line.section,
                'compute_method': form_line.compute_method,
            }
            if form_line.id in results:
                rounded, amount, move_lines, explanation = results[form_line.id]
                vals.update({
                    'amount': rounded, 'amount_unrounded': amount, 'amount_corrected': rounded,
                    'amount_manual': manual.get(form_line.code, 0.0),
                    'move_line_ids': [(6, 0, move_lines.ids)] if move_lines else False,
                    'explanation': explanation,
                    'is_auxiliary': '.' in form_line.code or (form_line.is_control and not form_line.code[:1].isdigit()),
                })
            line_commands.append((0, 0, vals))
        self.with_context(l10n_co_tax_force_write=True).write({
            'line_ids': line_commands,
            'computed_at': fields.Datetime.now(), 'computed_by': self.env.user.id,
            'fingerprint': self._compute_fingerprint(),
        })
        self._compute_controls(form, results, config)
        self._compute_warnings(config)
        if self.form_type == 'f300' and config.prorate_enabled:
            self._compute_prorate(config)
        self.message_post(body=_('Declaración calculada con %(form)s: total a pagar %(pay)s, saldo a favor %(favor)s.',
                                 form=form.display_name, pay=self._format_amount(self.amount_to_pay),
                                 favor=self._format_amount(self.amount_in_favor)))

    @api.model
    def _format_amount(self, amount):
        return '$ {:,.0f}'.format(amount).replace(',', '.')

    # ── Dominios ─────────────────────────────────────────────────────────

    def _base_domain(self, scope='all', city_filter=True):
        domain = Domain([
            ('company_id', '=', self.company_id.id),
            ('parent_state', '=', 'posted'),
            ('date', '>=', self.date_from),
            ('date', '<=', self.date_to),
            ('display_type', 'not in', ('line_section', 'line_note')),
        ])
        if scope == 'invoices':
            domain &= Domain('move_id.move_type', 'not in', REFUND_TYPES)
        elif scope == 'refunds':
            domain &= Domain('move_id.move_type', 'in', REFUND_TYPES)
        if city_filter and self.is_municipal:
            domain &= self._city_domain()
        return domain

    def _city_domain(self):
        """Journal items of the municipality: the city of the item, else the city of its entry.

        Items with no city at all count for the city of the company (and raise a warning).
        """
        city = self.city_id
        domain = Domain('city_id', '=', city.id) | (Domain('city_id', '=', False) & Domain('move_id.city_id', '=', city.id))
        if city == self.company_id.partner_id.city_id:
            domain |= Domain('city_id', '=', False) & Domain('move_id.city_id', '=', False)
        return domain

    @api.model
    def _account_domain(self, codes):
        included, excluded = self.env['l10n_co.tax.form.line']._parse_account_codes(codes)
        if not included:
            return Domain.FALSE
        domain = Domain.OR(Domain('account_id.code', '=like', '%s%%' % prefix) for prefix in included)
        for prefix in excluded:
            domain &= Domain('account_id.code', 'not =like', '%s%%' % prefix)
        return domain

    def _partner_filter(self, move_lines, partner_type, self_withholding=False):
        if partner_type == 'all':
            return move_lines
        want_company = partner_type == 'company'
        if self_withholding:
            # Self-withholdings go in the lines of the declarant's own person type
            return move_lines if bool(self.company_id.partner_id.is_company) == want_company else move_lines.browse()
        return move_lines.filtered(
            lambda aml: bool(aml.partner_id.commercial_partner_id.is_company or not aml.partner_id) == want_company)

    # ── Renglones ────────────────────────────────────────────────────────

    def _compute_form_line(self, form_line, values, manual, config, prorate_shares=None):
        """(amount, journal items, explanation) of one line, before sign and rounding."""
        AML = self.env['account.move.line']
        method = form_line.compute_method
        explanation = form_line.explanation or ''
        if method == 'formula':
            return evaluate_formula(form_line.formula, values), AML, explanation or _('Fórmula: %s', form_line.formula)
        if method == 'manual':
            return manual.get(form_line.code, 0.0), AML, explanation or _('Valor digitado: no sale de la contabilidad.')
        if method == 'system':
            return self._compute_system_line(form_line, values, config)
        scope = form_line.move_scope
        if method in ('concept_base', 'concept_tax'):
            family = self.env['l10n_co.tax.concept'].with_context(active_test=False).search(
                [('id', 'child_of', form_line.concept_ids.ids)])
            self_withholding = any(concept.tax_kind == 'self_withholding' for concept in form_line.concept_ids)
            if method == 'concept_base':
                move_lines = AML.search(self._base_domain(scope) & Domain('tax_ids.l10n_co_tax_concept_id', 'in', family.ids))
                if scope != 'refunds':
                    move_lines -= self._untaxed_income_moved_out(move_lines, family, config)
                move_lines = self._partner_filter(move_lines, form_line.partner_type, self_withholding)
                amount = sum(self._base_sign(aml, family) * aml.balance for aml in move_lines)
                default = _('Base de las líneas con impuestos de: %s', ', '.join(form_line.concept_ids.mapped('name')))
            else:
                move_lines = AML.search(self._base_domain(scope) & (
                    Domain('tax_line_id.l10n_co_tax_concept_id', 'in', family.ids)
                    | Domain('l10n_co_tax_concept_id', 'in', family.ids)))
                move_lines = self._partner_filter(move_lines, form_line.partner_type, self_withholding)
                amount = sum(self._tax_sign(aml) * aml.balance for aml in move_lines)
                default = _('Valor de los impuestos de: %s', ', '.join(form_line.concept_ids.mapped('name')))
                prorated = sum(prorate_shares.get(concept.id, 0.0) for concept in family) if prorate_shares and scope != 'refunds' else 0.0
                if prorated:
                    amount -= prorated
                    default += _(' · menos %(amount)s de IVA no descontable por prorrateo (contabilizado en %(move)s)',
                                 amount=self._format_amount(prorated), move=self.prorate_booked_move_id.name)
            if scope == 'refunds':
                amount = -amount
            if form_line.partner_type != 'all':
                default += ' · ' + dict(form_line._fields['partner_type'].selection)[form_line.partner_type]
            return amount, move_lines, explanation or default
        if method == 'account':
            move_lines = AML.search(self._base_domain(scope) & self._account_domain(form_line.account_codes))
            return (self._sum_amount(move_lines, form_line.amount_field), move_lines,
                    explanation or _('Cuentas %s', form_line.account_codes))
        if method == 'tag':
            move_lines = AML.search(self._base_domain(scope) & Domain('tax_tag_ids', 'in', form_line.tag_ids.ids))
            return (self._sum_amount(move_lines, form_line.amount_field), move_lines,
                    explanation or _('Etiquetas %s', ', '.join(form_line.tag_ids.mapped('name'))))
        return 0.0, AML, explanation

    @api.model
    def _base_sign(self, aml, family):
        tax = aml.tax_ids.filtered(lambda t: t.l10n_co_tax_concept_id in family)[:1]
        return -1 if tax.type_tax_use == 'sale' else 1

    @api.model
    def _tax_sign(self, aml):
        concept = aml.l10n_co_tax_concept_id or aml.tax_line_id.l10n_co_tax_concept_id
        if concept.code in REVERSAL_CONCEPTS:
            return 1
        kind = concept.tax_kind or concept.parent_id.tax_kind
        return 1 if kind in DEBIT_NATURE_KINDS else -1

    @api.model
    def _sum_amount(self, move_lines, amount_field):
        if amount_field == 'debit':
            return sum(move_lines.mapped('debit'))
        if amount_field == 'credit':
            return sum(move_lines.mapped('credit'))
        balance = sum(move_lines.mapped('balance'))
        return -balance if amount_field == 'credit_balance' else balance

    # ── Cálculos especiales ──────────────────────────────────────────────

    def _compute_system_line(self, form_line, values, config):
        AML = self.env['account.move.line']
        key = form_line.system_key
        form = form_line.form_id
        if key == 'previous_balance':
            return self._compute_previous_balance(form)
        if key == 'penalty':
            return self._compute_penalty(form, values)
        if key == 'interest':
            return self._compute_interest(form, values)
        if key == 'prorate_non_deductible':
            return self.prorate_non_deductible, AML, _('IVA no descontable por prorrateo (art. 490 E.T.).')
        if key in UNTAXED_INCOME_FIELDS:
            return self._compute_untaxed_income(key, config)
        if key == 'vat_untaxed_purchases':
            return self._compute_untaxed_purchases()
        if key in ('ica_gross_income', 'ica_outside_income'):
            return self._compute_ica_income(key, config)
        if key == 'ica_tax_by_activity':
            return self._compute_ica_by_activity(values.get(form.ica_taxable_code, 0.0), config)
        city_config = config.city_ids.filtered(lambda line: line.city_id == self.city_id)[:1]
        municipality = self.municipality_id
        ica = values.get(form.ica_tax_code, 0.0)
        if key == 'ica_ads':
            if not city_config.declare_ads:
                return 0.0, AML, _('La compañía no declara avisos y tableros en este municipio.')
            return ica * municipality.ads_rate / 100, AML, _('%(rate)s %% del impuesto de industria y comercio.', rate=municipality.ads_rate)
        if key == 'ica_bomberil':
            return self._compute_bomberil(values, form, city_config)
        if key == 'ica_advance':
            if not city_config.calculate_advance or not municipality.advance_rate:
                return 0.0, AML, _('El municipio no cobra anticipo o la compañía no lo liquida.')
            return ica * municipality.advance_rate / 100, AML, _('%(rate)s %% del impuesto.', rate=municipality.advance_rate)
        if key == 'ica_previous_advance':
            previous = self._find_previous_return()
            line = previous.line_ids.filtered(lambda l: l.form_line_id.system_key == 'ica_advance')[:1]
            return line.amount, AML, _('Anticipo liquidado en %s.', previous.name) if previous else _('Sin declaración anterior.')
        if key == 'ica_withholdings_received':
            concept = self.env.ref('l10n_co_tax_assistant_ai.concept_ica_withholding_received')
            move_lines = AML.search(self._base_domain() & Domain('tax_line_id.l10n_co_tax_concept_id', '=', concept.id))
            return sum(move_lines.mapped('balance')), move_lines, _('ReteICA que le practicaron en el municipio.')
        return 0.0, AML, ''

    def _find_previous_return(self):
        self.ensure_one()
        if self.previous_return_id:
            return self.previous_return_id
        return self.search([
            ('company_id', '=', self.company_id.id), ('form_type', '=', self.form_type),
            ('city_id', '=', self.city_id.id), ('state', '=', 'filed'), ('superseded', '=', False),
            ('date_to', '<', self.date_from), ('id', '!=', self.id),
        ], order='date_to desc', limit=1)

    def _compute_previous_balance(self, form):
        AML = self.env['account.move.line']
        previous = self._find_previous_return()
        self.with_context(l10n_co_tax_force_write=True).write({
            'previous_return_id': previous.id, 'previous_balance': previous.amount_in_favor})
        if not previous:
            return 0.0, AML, _('No hay una declaración anterior marcada como presentada: el saldo a favor queda en cero.')
        return previous.amount_in_favor, AML, _('Saldo a favor de %(name)s (formulario %(number)s).',
                                                 name=previous.name, number=previous.official_number or '-')

    def _months_late(self):
        """Months or fractions of month between the due date and the filing date (art. 641 E.T.)."""
        due, filed = self.due_date, self.filing_date
        if not due or not filed or filed <= due:
            return 0
        months = (filed.year - due.year) * 12 + filed.month - due.month
        if filed.day > due.day:
            months += 1
        return max(months, 1)

    def _compute_penalty(self, form, values):
        """Late filing penalty (art. 641 E.T.), never below the minimum penalty (art. 639 E.T.)."""
        AML = self.env['account.move.line']
        months = self._months_late()
        if not months:
            self.with_context(l10n_co_tax_force_write=True).write({'penalty_amount': 0, 'penalty_detail': False})
            return 0.0, AML, _('Sin sanción: se presenta a tiempo (vence %s).', self.due_date or '-')
        year = self.env['l10n_co.tax.year']._get_year(self.filing_date.year)
        tax = values.get(form.penalty_base_code or '', 0.0)
        if tax > 0:
            amount = min(tax * 0.05 * months, tax)
            detail = _('5 %% del impuesto a cargo (%(tax)s) por %(months)s mes(es) o fracción de retardo, sin exceder '
                       'el 100 %% del impuesto (art. 641 E.T.).', tax=self._format_amount(tax), months=months)
        else:
            income = values.get(form.income_base_code or '', 0.0)
            favor = self.amount_in_favor
            cap = min(income * 0.05, 2 * favor if favor else 2500 * year.uvt)
            amount = min(income * 0.005 * months, cap)
            detail = _('Sin impuesto a cargo: 0,5 %% de los ingresos brutos (%(income)s) por %(months)s mes(es), sin exceder '
                       'el 5 %% de los ingresos, el doble del saldo a favor o 2.500 UVT (art. 641 E.T.).',
                       income=self._format_amount(income), months=months)
        if amount < year.min_penalty_amount:
            amount = year.min_penalty_amount
            detail += ' ' + _('Se ajusta a la sanción mínima de %(uvt)s UVT (art. 639 E.T.).', uvt='%g' % year.min_penalty_uvt)
        detail += ' ' + _('No incluye la reducción del art. 640 E.T., que depende de los antecedentes del contribuyente.')
        self.with_context(l10n_co_tax_force_write=True).write({'penalty_amount': amount, 'penalty_detail': detail})
        return amount, AML, detail

    def _compute_interest(self, form, values):
        """Late payment interest (arts. 634 and 635 E.T.): simple daily interest on the tax due."""
        AML = self.env['account.move.line']
        capital = values.get(form.penalty_base_code or '', 0.0)
        payment = self.payment_date or self.filing_date
        if not self.due_date or not payment or payment <= self.due_date or capital <= 0:
            self.with_context(l10n_co_tax_force_write=True).write({'interest_amount': 0, 'interest_detail': False})
            return 0.0, AML, _('Sin intereses: el pago es oportuno o no hay impuesto a cargo.')
        Rate = self.env['l10n_co.tax.interest.rate']
        total, day, by_rate, missing = 0.0, self.due_date + timedelta(days=1), defaultdict(int), set()
        last_rate = 0.0
        while day <= payment:
            rate = Rate._get_rate(day)
            if rate:
                last_rate = rate.rate
            else:
                missing.add(day.strftime('%Y-%m'))
            year_days = 366 if day.year % 4 == 0 and (day.year % 100 or day.year % 400 == 0) else 365
            total += capital * (last_rate / 100) / year_days
            by_rate[last_rate] += 1
            day += timedelta(days=1)
        detail = _('Capital %(capital)s; %(days)s día(s) de mora desde el %(due)s. ', capital=self._format_amount(capital),
                   days=(payment - self.due_date).days, due=self.due_date)
        detail += '; '.join(self.env._('%(days)s día(s) al %(rate)s %% anual', days=days, rate=rate)
                            for rate, days in by_rate.items())
        if missing:
            detail += ' ' + _('Sin tasa registrada para %s: se usó la última conocida.', ', '.join(sorted(missing)))
        self.with_context(l10n_co_tax_force_write=True).write({'interest_amount': total, 'interest_detail': detail})
        return total, AML, detail

    # ── ICA ──────────────────────────────────────────────────────────────

    def _income_domain(self, config):
        return self._account_domain(config.ica_income_account_codes or '4, -4175')

    def _effective_city(self, aml):
        return aml.city_id or aml.move_id.city_id or self.company_id.partner_id.city_id

    def _compute_untaxed_income(self, key, config):
        """Income of the accounts set in the config that carries no VAT tax.

        What was invoiced with its VAT (0 % included) already goes to the line of its concept,
        so only the items without any VAT tax are added here: they are not counted twice.
        """
        accounts = config[UNTAXED_INCOME_FIELDS[key]] if config else self.env['account.account']
        if not accounts:
            return 0.0, self.env['account.move.line'], _(
                'Sin cuentas en Configuración › Declaraciones › IVA: ingresos sin impuesto.')
        # Sales invoiced with another 0 % tax (e.g. excluded on a not taxed account) come here too;
        # their credit notes stay in the returns line, as the rest of the credit notes
        other_codes = [code for other, code in UNTAXED_INCOME_CONCEPTS.items() if other != key]
        reclassified = (Domain('move_id.move_type', 'not in', REFUND_TYPES)
                        & Domain('tax_ids', 'any', [('l10n_co_tax_concept_id.code', 'in', other_codes)])
                        & Domain('tax_ids', 'not any', [('l10n_co_tax_concept_id.tax_kind', '=', 'vat_generated')]))
        move_lines = self.env['account.move.line'].search(
            self._base_domain() & Domain('account_id', 'in', accounts.ids) & Domain('tax_line_id', '=', False)
            & (Domain('tax_ids', 'not any', [('l10n_co_tax_concept_id.tax_kind', 'in', VAT_KINDS)]) | reclassified))
        return (self._sum_amount(move_lines, 'credit_balance'), move_lines,
                _('Apuntes de las cuentas %s sin impuesto de IVA o con otro impuesto del 0 %%.',
                  ', '.join(accounts.mapped('code'))))

    def _compute_untaxed_purchases(self):
        """Vendor bill lines without VAT: excluded, exempt and not taxed purchases bought with no tax.

        Lines with a deductible VAT or a 0 % purchase tax already go to their own line; INC, withholdings
        or a VAT that is not declared (fixed assets) do not make a purchase taxed.
        """
        move_lines = self.env['account.move.line'].search(
            self._base_domain('invoices') & Domain('move_id.move_type', '=', 'in_invoice')
            & Domain('display_type', '=', 'product')
            & Domain('tax_ids', 'not any', [('l10n_co_tax_concept_id.tax_kind', 'in', PURCHASE_VAT_KINDS)]))
        return (self._sum_amount(move_lines, 'balance'), move_lines,
                _('Líneas de facturas de proveedor sin impuesto de IVA.'))

    def _untaxed_income_moved_out(self, move_lines, family, config):
        """Items of a 0 % tax line (exempt, excluded, not taxed) declared by their account instead.

        They go to the line of the account in the config (see ``_compute_untaxed_income``).
        """
        AML = self.env['account.move.line']
        if self.form_type != 'f300' or not config:
            return AML
        target_by_account = {}
        for key, code in UNTAXED_INCOME_CONCEPTS.items():
            for account in config[UNTAXED_INCOME_FIELDS[key]]:
                target_by_account.setdefault(account.id, code)
        if not target_by_account:
            return AML

        def moved(aml):
            target = target_by_account.get(aml.account_id.id)
            if not target or aml.move_id.move_type in REFUND_TYPES:
                return False
            concepts = aml.tax_ids.l10n_co_tax_concept_id
            if any(concept.tax_kind == 'vat_generated' for concept in concepts):
                return False
            own = (concepts & family).mapped('code')
            return bool(own) and all(code in UNTAXED_INCOME_CONCEPTS.values() and code != target for code in own)
        return move_lines.filtered(moved)

    def _compute_ica_income(self, key, config):
        move_lines = self.env['account.move.line'].search(self._base_domain(city_filter=False) & self._income_domain(config))
        if key == 'ica_gross_income':
            return (self._sum_amount(move_lines, 'credit_balance'), move_lines,
                    _('Ingresos ordinarios y extraordinarios del periodo en todo el país (cuentas %s).',
                      config.ica_income_account_codes or '4, -4175'))
        outside = move_lines.filtered(lambda aml: self._effective_city(aml) != self.city_id)
        return (self._sum_amount(outside, 'credit_balance'), outside,
                _('Ingresos cuyos apuntes tienen una ciudad distinta de %s.', self.city_id.name))

    def _compute_ica_by_activity(self, taxable, config):
        AML = self.env['account.move.line']
        activities = config.ciiu_activity_ids
        shares = {}
        if activities:
            for activity in activities:
                move_lines = AML.search(self._base_domain() & self._account_domain(activity.account_codes))
                shares[activity.classification_id] = shares.get(activity.classification_id, 0.0) + \
                    self._sum_amount(move_lines, 'credit_balance')
        main = self.company_id.partner_id.classification_id
        if not shares or not sum(shares.values()):
            shares = {main: 1.0} if main else {}
        if not shares:
            self._add_warning('critical', _('La compañía no tiene actividad CIIU principal: no se puede liquidar el ICA.'))
            return 0.0, AML, _('Sin actividad económica.')
        total_share = sum(shares.values())
        tax, rows = 0.0, []
        for classification, share in shares.items():
            income = taxable * share / total_share
            rate, source = self.municipality_id._get_activity_rate(classification, self.company_id)
            if not rate:
                self._add_warning('critical', _('La actividad %(ciiu)s no tiene tarifa de ICA en %(city)s.',
                                                ciiu=classification.display_name, city=self.city_id.name))
            tax += income * rate / 1000
            rows.append((0, 0, {'classification_id': classification.id, 'income': income, 'rate_per_mil': rate,
                                'tax': income * rate / 1000, 'source': source}))
        self.with_context(l10n_co_tax_force_write=True).write({'activity_ids_ica': rows})
        return tax, AML, _('Ingresos gravables por la tarifa por mil de cada actividad (ver pestaña Actividades ICA).')

    def _compute_bomberil(self, values, form, city_config):
        AML = self.env['account.move.line']
        municipality = self.municipality_id
        if not municipality.bomberil_rate or (city_config and not city_config.declare_bomberil):
            return 0.0, AML, _('Sin sobretasa bomberil en el municipio o la compañía no la declara.')
        if municipality.bomberil_min_income_uvt:
            threshold = self.env['l10n_co.tax.year']._uvt_to_amount(municipality.bomberil_min_income_uvt, self.date_to)
            income = values.get(form.ica_taxable_code, 0.0)
            if income <= threshold:
                return 0.0, AML, _('Los ingresos netos (%(income)s) no superan %(uvt)s UVT (%(threshold)s): no hay sobretasa.',
                                   income=self._format_amount(income), uvt=municipality.bomberil_min_income_uvt,
                                   threshold=self._format_amount(threshold))
        base = values.get(form.ica_tax_code, 0.0)
        if municipality.bomberil_base == 'ica_ads':
            base += sum(values.get(line.code, 0.0) for line in form.line_ids if line.system_key == 'ica_ads')
        return base * municipality.bomberil_rate / 100, AML, _('%(rate)s %% del impuesto.', rate=municipality.bomberil_rate)

    # ── Controles y avisos ───────────────────────────────────────────────

    def _compute_controls(self, form, results, config):
        """Each control line against the net credit movement of its accounts (CA-03)."""
        AML = self.env['account.move.line']
        declared_lines = AML.browse()
        for _rounded, _amount, move_lines, _explanation in results.values():
            declared_lines |= move_lines
        tolerance = config.control_tolerance if config else 1000.0
        commands = []
        for form_line in form.line_ids.filtered('is_control'):
            codes = form_line.control_account_codes
            if self.form_type in ('reteica_bogota', 'reteica_municipal') and self.municipality_id.reteica_account_codes:
                codes = self.municipality_id.reteica_account_codes
            move_lines = AML.search(
                self._base_domain(city_filter=self.form_type in ('reteica_bogota', 'reteica_municipal'))
                & self._account_domain(codes) & Domain('journal_id.type', 'not in', CASH_JOURNAL_TYPES))
            books = -sum(move_lines.mapped('balance'))
            declared = results[form_line.id][1]
            difference = declared - books
            unexplained = move_lines - declared_lines
            state = 'error' if abs(difference) > tolerance else 'ok'
            explanation = _('Renglón %(code)s frente al movimiento crédito neto de %(codes)s del periodo, sin pagos '
                            '(diarios de banco y caja).', code=form_line.code, codes=codes)
            if state == 'error' and unexplained:
                explanation += ' ' + _('%s apunte(s) de esas cuentas no salen de un impuesto con concepto: '
                                       'revíselos (asientos manuales, impuestos sin concepto).', len(unexplained))
            commands.append((0, 0, {
                'name': _('Renglón %(code)s · %(name)s', code=form_line.code, name=form_line.name),
                'account_codes': codes, 'declared_amount': declared, 'books_amount': books, 'difference': difference,
                'state': state, 'move_line_ids': [(6, 0, unexplained.ids)], 'explanation': explanation,
            }))
        self.with_context(l10n_co_tax_force_write=True).write({'control_ids': commands})

    def _add_warning(self, severity, message, move_lines=None):
        self.with_context(l10n_co_tax_force_write=True).write({'warning_ids': [(0, 0, {
            'severity': severity, 'message': message, 'move_line_ids': [(6, 0, move_lines.ids)] if move_lines else False})]})

    def _compute_warnings(self, config):
        AML = self.env['account.move.line']
        # Impuestos usados en el periodo sin concepto: sus valores no llegan a ningún renglón
        no_concept = AML.search(self._base_domain() & Domain('tax_line_id', '!=', False)
                                & Domain('tax_line_id.l10n_co_tax_concept_id', '=', False)
                                & Domain('l10n_co_tax_concept_id', '=', False))
        if no_concept:
            self._add_warning('critical', _(
                'Impuestos usados en el periodo sin concepto tributario: %s. Asígneles el concepto '
                '(Configuración › Asignar conceptos a impuestos) y vuelva a calcular.',
                ', '.join(sorted(set(no_concept.mapped('tax_line_id.name'))))), no_concept)
        if self.form_type == 'f300':
            untaxed = AML.search(self._base_domain() & Domain('move_id.move_type', 'in', ('out_invoice', 'out_refund'))
                                 & Domain('display_type', '=', 'product') & Domain('tax_ids', '=', False))
            if untaxed:
                self._add_warning('critical', _(
                    '%s línea(s) de venta sin impuesto. Cada venta debe llevar su impuesto, aunque sea de 0 %% '
                    '(exento, excluido o no gravado), para ir al renglón que le corresponde.', len(untaxed)), untaxed)
        if self.is_municipal and self.form_type in ('fun_ica', 'ica_bogota'):
            no_city = AML.search(self._base_domain(city_filter=False) & self._income_domain(config)
                                 & Domain('city_id', '=', False) & Domain('move_id.city_id', '=', False))
            if no_city:
                self._add_warning('warning', _(
                    '%(count)s apunte(s) de ingreso sin ciudad: se atribuyen a %(city)s, la ciudad de la compañía.',
                    count=len(no_city), city=self.company_id.partner_id.city_id.name or '-'), no_city)
        if self.due_date and fields.Date.context_today(self) > self.due_date and not self.filing_date:
            self._add_warning('warning', _('La declaración venció el %s: indique la fecha de presentación para liquidar '
                                           'la sanción por extemporaneidad.', self.due_date))
        if self.form_type == 'f350' and self.amount_to_pay:
            self._check_withholding_payment()

    def _check_withholding_payment(self):
        """Art. 580-1 E.T.: a withholding return filed without full payment has no legal effect."""
        filed, paid, due = self.filing_date, self.payment_date, self.due_date
        if not paid:
            self._add_warning('warning', _(
                'Pague la totalidad al presentar: una declaración de retención presentada sin pago total no produce '
                'efecto legal (art. 580-1 E.T.). Si se presenta antes del vencimiento, produce efectos si el pago total '
                'se hace dentro de los dos meses siguientes al vencimiento, con intereses.'))
        elif filed and paid > filed and due:
            limit = fields.Date.add(due, months=2)
            if filed <= due and paid <= limit:
                self._add_warning('info', _(
                    'Presentada a tiempo y pagada el %(paid)s, dentro de los dos meses siguientes al vencimiento: produce '
                    'efectos, con intereses de mora (art. 580-1 E.T.).', paid=paid))
            else:
                self._add_warning('critical', _(
                    'Con el pago del %(paid)s la declaración no produce efecto legal (art. 580-1 E.T.): equivale a no '
                    'presentada y debe presentarse de nuevo con pago, sanción por extemporaneidad e intereses. Excepción: '
                    'si lo dejado de pagar no supera 10 UVT y se paga dentro del año siguiente al vencimiento.', paid=paid))

    # ── Prorrateo de IVA (art. 490 E.T.) ─────────────────────────────────

    def _prorate_is_booked(self, config):
        """The prorate goes in the form without an adjustment entry of the assistant (it was booked elsewhere)."""
        return (self.form_type == 'f300' and config.prorate_enabled and self.prorate_booked_move_id.state == 'posted'
                and not (self.prorate_move_id and self.prorate_move_id.state == 'posted'))

    def _prorate_split(self, config):
        """Percent, VAT by kind and non deductible VAT by concept of the deductible VAT of the period."""
        AML = self.env['account.move.line']
        numerator = -sum(AML.search(self._base_domain() & Domain('account_id', 'in', config.prorate_numerator_account_ids.ids)).mapped('balance'))
        denominator = -sum(AML.search(self._base_domain() & Domain('account_id', 'in', config.prorate_denominator_account_ids.ids)).mapped('balance'))
        percent = numerator / denominator if denominator else 1.0
        deductible = AML.search(self._base_domain('invoices') & Domain('tax_line_id.l10n_co_tax_concept_id.tax_kind', '=', 'vat_deductible'))
        totals = defaultdict(float)
        shares = defaultdict(float)
        for aml in deductible:
            kind = self._prorate_kind(aml, config)
            totals[kind] += aml.balance
            share = aml.balance if kind == 'excluded' else 0.0 if kind == 'taxable' else aml.balance * (1 - percent)
            shares[aml.tax_line_id.l10n_co_tax_concept_id.id] += share
        return {'percent': percent, 'numerator': numerator, 'denominator': denominator,
                'taxable': totals['taxable'], 'excluded': totals['excluded'], 'common': totals['common'],
                'non_deductible': totals['excluded'] + totals['common'] * (1 - percent), 'shares': dict(shares)}

    def _compute_prorate(self, config):
        split = self._prorate_split(config)
        non_deductible = split['non_deductible']
        booked = 0.0
        if self.prorate_booked_move_id and config.prorate_expense_account_id:
            booked = sum(self.prorate_booked_move_id.line_ids.filtered(
                lambda line: line.account_id == config.prorate_expense_account_id).mapped('balance'))
        self.with_context(l10n_co_tax_force_write=True).write({
            'prorate_percent': split['percent'] * 100, 'prorate_numerator': split['numerator'],
            'prorate_denominator': split['denominator'], 'prorate_common_vat': split['common'],
            'prorate_direct_taxable_vat': split['taxable'], 'prorate_direct_excluded_vat': split['excluded'],
            'prorate_non_deductible': non_deductible, 'prorate_booked_amount': booked,
        })
        if self._prorate_is_booked(config):
            if not config.prorate_expense_account_id:
                self._add_warning('warning', _(
                    'Prorrateo aplicado según %s: configure la cuenta de costo o gasto del ajuste para comparar el gasto '
                    'registrado con el calculado.', self.prorate_booked_move_id.name))
            elif abs(booked - non_deductible) > config.control_tolerance:
                self._add_warning('warning', _(
                    'Prorrateo: %(move)s registra %(booked)s en %(account)s y el IVA no descontable calculado es '
                    '%(amount)s (diferencia %(diff)s). Revise el asiento o las compras del periodo.',
                    move=self.prorate_booked_move_id.name, booked=self._format_amount(booked),
                    account=config.prorate_expense_account_id.display_name, amount=self._format_amount(non_deductible),
                    diff=self._format_amount(booked - non_deductible)))
        elif non_deductible and not (self.prorate_move_id and self.prorate_move_id.state == 'posted'):
            self._add_warning('warning', _(
                'Prorrateo: %(amount)s de IVA no es descontable (%(pct).2f %% descontable). Proponga el asiento de '
                'ajuste o indique el asiento donde ya se contabilizó; el F300 cambia cuando el ajuste esté '
                'contabilizado.', amount=self._format_amount(non_deductible), pct=split['percent'] * 100))

    def _prorate_kind(self, aml, config):
        if config.prorate_method == 'tag':
            tags = aml.tax_tag_ids
            if tags & config.prorate_taxable_tag_ids:
                return 'taxable'
            if tags & config.prorate_excluded_tag_ids:
                return 'excluded'
            return 'common'
        # The analytic distribution of the base lines of the same invoice and tax
        base_lines = aml.move_id.line_ids.filtered(lambda line: aml.tax_line_id in line.tax_ids)
        analytic_ids = {int(account_id) for line in base_lines for key in (line.analytic_distribution or {})
                        for account_id in key.split(',')}
        if analytic_ids & set(config.prorate_taxable_analytic_ids.ids):
            return 'taxable'
        if analytic_ids & set(config.prorate_excluded_analytic_ids.ids):
            return 'excluded'
        return 'common'

    def action_propose_prorate_move(self):
        """Draft adjustment entry for the non deductible VAT: the accountant decides whether to post it."""
        self.ensure_one()
        self._check_state('draft', 'review')
        config = self.env['l10n_co.tax.config']._get_config(self.company_id, raise_if_missing=True)
        if not config.prorate_enabled or not self.prorate_non_deductible:
            raise UserError(_('No hay IVA no descontable por prorrateo en esta declaración.'))
        if self.prorate_booked_move_id:
            raise UserError(_('El prorrateo ya está contabilizado en %s: no se propone otro asiento.',
                              self.prorate_booked_move_id.name))
        if not config.prorate_journal_id or not config.prorate_expense_account_id:
            raise UserError(_('Configure el diario y la cuenta de costo o gasto del ajuste de prorrateo.'))
        if self.prorate_move_id and self.prorate_move_id.state == 'draft':
            self.prorate_move_id.unlink()
        AML = self.env['account.move.line']
        deductible = AML.search(self._base_domain('invoices') & Domain('tax_line_id.l10n_co_tax_concept_id.tax_kind', '=', 'vat_deductible'))
        percent = self.prorate_percent / 100
        by_key = defaultdict(float)
        for aml in deductible:
            kind = self._prorate_kind(aml, config)
            share = aml.balance if kind == 'excluded' else 0.0 if kind == 'taxable' else aml.balance * (1 - percent)
            by_key[(aml.account_id, aml.tax_line_id.l10n_co_tax_concept_id)] += share
        currency = self.company_id.currency_id
        lines, total = [], 0.0
        for (account, concept), amount in by_key.items():
            amount = currency.round(amount)
            if not amount:
                continue
            total += amount
            lines.append((0, 0, {'account_id': account.id, 'name': _('IVA no descontable por prorrateo - %s', concept.name),
                                 'credit': amount, 'l10n_co_tax_concept_id': concept.id}))
        lines.append((0, 0, {'account_id': config.prorate_expense_account_id.id, 'debit': total,
                             'name': _('IVA no descontable por prorrateo (art. 490 E.T.)')}))
        move = self.env['account.move'].create({
            'move_type': 'entry', 'journal_id': config.prorate_journal_id.id, 'date': self.date_to,
            'ref': _('Prorrateo de IVA %s', self.period_name), 'line_ids': lines,
        })
        self.with_context(l10n_co_tax_force_write=True).prorate_move_id = move
        return {'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': move.id, 'view_mode': 'form'}

    def action_open_prorate_move(self):
        self.ensure_one()
        return {'type': 'ir.actions.act_window', 'res_model': 'account.move', 'res_id': self.prorate_move_id.id, 'view_mode': 'form'}


class AccountMoveLine(models.Model):
    _inherit = 'account.move.line'

    l10n_co_tax_concept_id = fields.Many2one(
        'l10n_co.tax.concept', 'Concepto tributario', index='btree_not_null',
        help='Para apuntes manuales a cuentas de impuestos (ajustes, prorrateo, reclasificaciones): el asistente '
             'de impuestos los suma en el renglón de este concepto, igual que si vinieran de un impuesto.')
