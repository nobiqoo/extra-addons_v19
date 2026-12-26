# -*- coding: utf-8 -*-
"""
Working papers (Excel) and annex of observations (PDF and Excel) of a return: they let the
accountant rebuild every figure of the draft without entering Odoo, and every row keeps a link
to its journal item.
"""
import io
import json
from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_datetime

from .l10n_co_tax_return_compute import UNTAXED_INCOME_FIELDS
from .l10n_co_tax_review import ACTIONS, ISSUE_TYPES, SEVERITIES

REFUND_TYPES = ('out_refund', 'in_refund')


class L10nCoTaxReturn(models.Model):
    _inherit = 'l10n_co.tax.return'

    # ── Acciones ─────────────────────────────────────────────────────────

    def action_export_workpapers(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_('Calcule la declaración antes de generar los papeles de trabajo.'))
        attachment = self._attach(_('Papeles de trabajo %s.xlsx', self.name), self._render_workpapers(),
                                  'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.message_post(body=_('Papeles de trabajo generados.'), attachment_ids=attachment.ids)
        return self._download(attachment)

    def action_export_annex(self):
        self.ensure_one()
        if not self.observation_ids:
            raise UserError(_('La declaración no tiene observaciones.'))
        pdf = self._attach(_('Anexo de observaciones %s.pdf', self.name), self._render_annex_pdf(), 'application/pdf')
        xlsx = self._attach(_('Anexo de observaciones %s.xlsx', self.name), self._render_annex_xlsx(),
                            'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        self.message_post(body=_('Anexo de observaciones generado (PDF y Excel).'), attachment_ids=(pdf | xlsx).ids)
        return self._download(pdf)

    def _attach(self, name, content, mimetype):
        return self.env['ir.attachment'].create({
            'name': name.replace('/', '-'), 'raw': content, 'mimetype': mimetype, 'res_model': self._name, 'res_id': self.id})

    def _download(self, attachment):
        return {'type': 'ir.actions.act_url', 'url': f'/web/content/{attachment.id}?download=true', 'target': 'self'}

    def _record_url(self, record):
        base = self.get_base_url()
        return f'{base}/odoo/{record._name}/{record.id}'

    # ── Papeles de trabajo ───────────────────────────────────────────────

    def _render_workpapers(self):
        import xlsxwriter
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {'in_memory': True})
        f = {
            'title': book.add_format({'bold': True, 'font_size': 14, 'font_color': '#714B67'}),
            'head': book.add_format({'bold': True, 'bg_color': '#714B67', 'font_color': 'white', 'border': 1, 'text_wrap': True,
                                     'valign': 'vcenter'}),
            'money': book.add_format({'num_format': '#,##0', 'border': 1}),
            'pct': book.add_format({'num_format': '0.00##', 'border': 1}),
            'text': book.add_format({'border': 1, 'text_wrap': True, 'valign': 'top'}),
            'bold': book.add_format({'bold': True, 'border': 1}),
            'bold_money': book.add_format({'bold': True, 'num_format': '#,##0', 'border': 1}),
            'section': book.add_format({'bold': True, 'bg_color': '#E9E1E7', 'border': 1}),
            'red_money': book.add_format({'num_format': '#,##0', 'border': 1, 'font_color': '#C00000'}),
            'link': book.add_format({'font_color': 'blue', 'underline': 1, 'border': 1}),
        }
        self._sheet_summary(book, f)
        self._sheet_how(book, f)
        self._sheet_partners(book, f)
        self._sheet_details(book, f)
        if self.form_type in ('f350', 'reteica_bogota', 'reteica_municipal'):
            self._sheet_rates(book, f)
        if self.form_type == 'f300':
            self._sheet_sales_purchases(book, f)
            if self.prorate_denominator:
                self._sheet_prorate(book, f)
        if self.form_type in ('fun_ica', 'ica_bogota'):
            self._sheet_ica(book, f)
        self._sheet_off_books(book, f)
        self._sheet_controls(book, f)
        if self.observation_ids:
            self._sheet_observations(book.add_worksheet(_('Observaciones')), f)
        book.close()
        return output.getvalue()

    def _header(self, sheet, f, title, columns, widths):
        sheet.write(0, 0, title, f['title'])
        sheet.write(1, 0, _('%(company)s · %(name)s · generado el %(date)s por %(user)s', company=self.company_id.name,
                            name=self.name, date=format_datetime(self.env, fields.Datetime.now()), user=self.env.user.name))
        for col, (column, width) in enumerate(zip(columns, widths)):
            sheet.write(3, col, column, f['head'])
            sheet.set_column(col, col, width)
        sheet.freeze_panes(4, 0)
        return 4

    def _value_lines(self):
        return self.line_ids.filtered(lambda line: not line.display_type)

    def _sheet_summary(self, book, f):
        sheet = book.add_worksheet(_('Resumen'))
        row = self._header(sheet, f, _('Resumen del borrador'),
                           [_('Renglón'), _('Concepto'), _('Valor contable'), _('Valor con correcciones'), _('Diferencia')],
                           [10, 70, 18, 20, 16])
        for line in self.line_ids:
            if line.display_type:
                sheet.merge_range(row, 0, row, 4, line.name, f['section'])
            else:
                sheet.write(row, 0, line.code, f['bold'] if not line.is_auxiliary else f['text'])
                sheet.write(row, 1, line.name, f['text'])
                sheet.write_number(row, 2, line.amount, f['money'])
                sheet.write_number(row, 3, line.amount_corrected, f['money'])
                difference = line.amount_corrected - line.amount
                sheet.write_number(row, 4, difference, f['red_money'] if difference else f['money'])
            row += 1
        row += 1
        for label, value in ((_('Total a pagar'), self.amount_to_pay), (_('Saldo a favor'), self.amount_in_favor),
                             (_('Vence'), str(self.due_date or '')), (_('Estado'), dict(self._fields['state'].selection)[self.state]),
                             (_('Revisión de IA'), dict(self._fields['ai_review_state'].selection)[self.ai_review_state])):
            sheet.write(row, 1, label, f['bold'])
            if isinstance(value, float):
                sheet.write_number(row, 2, value, f['bold_money'])
            else:
                sheet.write(row, 2, value, f['text'])
            row += 1

    def _sheet_how(self, book, f):
        sheet = book.add_worksheet(_('Cómo se calculó'))
        methods = dict(self.env['l10n_co.tax.form.line']._fields['compute_method'].selection)
        row = self._header(sheet, f, _('Cómo se calculó cada renglón'),
                           [_('Renglón'), _('Concepto'), _('Cálculo'), _('Qué suma'), _('Documentos'), _('Tercero'),
                            _('Redondeo'), _('Explicación')], [10, 45, 22, 50, 18, 18, 14, 60])
        for line in self._value_lines():
            form_line = line.form_line_id
            if form_line.compute_method in ('concept_base', 'concept_tax'):
                what = ', '.join(form_line.concept_ids.mapped('display_name'))
            elif form_line.compute_method == 'account':
                what = _('Cuentas %s', form_line.account_codes)
            elif form_line.compute_method == 'tag':
                what = ', '.join(form_line.tag_ids.mapped('name'))
            elif form_line.compute_method == 'formula':
                what = form_line.formula
            elif form_line.compute_method == 'system':
                what = dict(form_line._fields['system_key'].selection).get(form_line.system_key, '')
            else:
                what = _('Valor digitado')
            values = [line.code, line.name, methods.get(form_line.compute_method, ''), what,
                      dict(form_line._fields['move_scope'].selection).get(form_line.move_scope, ''),
                      dict(form_line._fields['partner_type'].selection).get(form_line.partner_type, ''),
                      dict(form_line._fields['rounding'].selection).get(form_line.rounding, ''), line.explanation or '']
            for col, value in enumerate(values):
                sheet.write(row, col, value or '', f['text'])
            row += 1

    def _aml_values(self, line, aml):
        """(base, rate, value) of a journal item as summed in ``line``."""
        form_line = line.form_line_id
        refund = -1 if aml.move_id.move_type in REFUND_TYPES and form_line.move_scope == 'refunds' else 1
        if form_line.compute_method == 'concept_tax':
            value = self._tax_sign(aml) * aml.balance * refund
            return abs(aml.tax_base_amount) * (1 if value >= 0 else -1), abs(aml.tax_line_id.amount), value
        if form_line.compute_method == 'concept_base':
            family = self.env['l10n_co.tax.concept'].search([('id', 'child_of', form_line.concept_ids.ids)])
            value = self._base_sign(aml, family) * aml.balance * refund
            return value, None, value
        if form_line.system_key in UNTAXED_INCOME_FIELDS:
            value = self._sum_amount(aml, 'credit_balance')
            return value, None, value
        if form_line.system_key == 'vat_untaxed_purchases':
            return aml.balance, None, aml.balance
        value = self._sum_amount(aml, form_line.amount_field) if form_line.compute_method in ('account', 'tag') else aml.balance
        return None, None, value

    def _concept_of(self, aml, line):
        concept = aml.l10n_co_tax_concept_id or aml.tax_line_id.l10n_co_tax_concept_id
        if not concept:
            family = self.env['l10n_co.tax.concept'].search([('id', 'child_of', line.form_line_id.concept_ids.ids)])
            concept = aml.tax_ids.l10n_co_tax_concept_id.filtered(lambda c: c in family)[:1]
        return concept

    def _sheet_details(self, book, f):
        """One sheet per line with value: document, date, third party, account, city, concept, base, rate, value."""
        used = set()
        for line in self._value_lines().filtered(lambda l: l.move_line_ids and not l.is_auxiliary or l.code in ('35', '39', '40', '42', '54', '56', '66', '79', '129', '133')):
            amls = line.move_line_ids or self.line_ids.filtered(
                lambda aux: (aux.code or '').startswith(line.code + '.')).move_line_ids
            if not amls:
                continue
            name = ('R%s %s' % (line.code, line.name))[:31].replace('/', '-').replace(':', '').replace('[', '').replace(']', '')
            while name in used:
                name = name[:29] + '_'
            used.add(name)
            sheet = book.add_worksheet(name)
            row = self._header(sheet, f, _('Renglón %(code)s · %(name)s', code=line.code, name=line.name),
                               [_('Documento'), _('Fecha'), _('Tercero'), _('NIT'), _('Cuenta'), _('Ciudad'), _('Concepto'),
                                _('Base'), _('Tarifa (%)'), _('Valor'), _('Apunte en Odoo')],
                               [18, 11, 34, 14, 30, 16, 32, 15, 10, 15, 40])
            source_lines = line if line.move_line_ids else self.line_ids.filtered(lambda aux: (aux.code or '').startswith(line.code + '.'))
            total = 0.0
            for source in source_lines:
                for aml in source.move_line_ids.sorted(lambda a: (a.date, a.move_id.name or '')):
                    base, rate, value = self._aml_values(source, aml)
                    city = aml.city_id or aml.move_id.city_id if 'city_id' in aml._fields else False
                    values = [aml.move_id.name or '', str(aml.date), aml.partner_id.name or '', aml.partner_id.vat or '',
                              '%s %s' % (aml.account_id.code, aml.account_id.name), city.name if city else '',
                              self._concept_of(aml, source).name or '']
                    for col, value_text in enumerate(values):
                        sheet.write(row, col, value_text, f['text'])
                    if base is not None:
                        sheet.write_number(row, 7, base, f['money'])
                    if rate is not None:
                        sheet.write_number(row, 8, rate, f['pct'])
                    sheet.write_number(row, 9, value, f['money'])
                    sheet.write_url(row, 10, self._record_url(aml.move_id), f['link'], aml.move_id.name or _('Abrir'))
                    total += value
                    row += 1
            sheet.write(row, 6, _('Total del renglón (sin redondear)'), f['bold'])
            sheet.write_number(row, 9, total, f['bold_money'])
            sheet.write(row + 1, 6, _('Valor declarado (redondeado)'), f['bold'])
            sheet.write_number(row + 1, 9, line.amount, f['bold_money'])

    def _sheet_partners(self, book, f):
        sheet = book.add_worksheet(_('Resumen por tercero'))
        row = self._header(sheet, f, _('Base y valor por tercero y concepto'),
                           [_('Tercero'), _('NIT'), _('Renglón'), _('Concepto'), _('Base'), _('Valor')], [38, 15, 10, 45, 16, 16])
        totals = defaultdict(lambda: [0.0, 0.0])
        for line in self._value_lines().filtered(lambda l: l.form_line_id.compute_method in ('concept_base', 'concept_tax')):
            for aml in line.move_line_ids:
                base, _rate, value = self._aml_values(line, aml)
                key = (aml.partner_id.commercial_partner_id, line.code, self._concept_of(aml, line))
                if line.form_line_id.compute_method == 'concept_tax':
                    totals[key][1] += value
                    totals[key][0] += base or 0.0
                else:
                    totals[key][0] += value
        for (partner, code, concept), (base, value) in sorted(totals.items(), key=lambda item: (item[0][0].name or '', item[0][1])):
            for col, text in enumerate([partner.name or _('Sin tercero'), partner.vat or '', code, concept.name or '']):
                sheet.write(row, col, text, f['text'])
            sheet.write_number(row, 4, base, f['money'])
            sheet.write_number(row, 5, value, f['money'])
            row += 1

    def _sheet_rates(self, book, f):
        sheet = book.add_worksheet(_('Recálculo de tarifa'))
        row = self._header(sheet, f, _('Base × tarifa vigente frente a lo contabilizado'),
                           [_('Documento'), _('Fecha'), _('Tercero'), _('Concepto'), _('Base'), _('Tarifa aplicada'),
                            _('Tarifa vigente'), _('Valor recalculado'), _('Valor contabilizado'), _('Diferencia')],
                           [18, 11, 34, 34, 15, 12, 12, 16, 16, 14])
        for line in self._value_lines().filtered(lambda l: l.form_line_id.compute_method == 'concept_tax'):
            for aml in line.move_line_ids.filtered('tax_line_id'):
                concept = self._concept_of(aml, line)
                rate = concept._get_rate(aml.date, aml.partner_id) if concept else False
                base = abs(aml.tax_base_amount)
                booked = abs(aml.balance)
                applied = abs(aml.tax_line_id.amount)
                current = rate.rate if rate else applied
                if (concept.tax_kind or concept.parent_id.tax_kind) == 'vat_withholding' and rate:
                    # ReteIVA: the rate applies to the VAT, not to the base (15 % of 19 % = 2,85 % of the base)
                    vat_rates = aml.move_id.line_ids.tax_ids.filtered(
                        lambda t: t.l10n_co_tax_concept_id.tax_kind in ('vat_deductible', 'vat_generated')).mapped('amount')
                    current = rate.rate * (max(vat_rates) if vat_rates else 19.0) / 100
                recalculated = base * current / 100
                values = [aml.move_id.name or '', str(aml.date), aml.partner_id.name or '', concept.name or '']
                for col, text in enumerate(values):
                    sheet.write(row, col, text, f['text'])
                sheet.write_number(row, 4, base, f['money'])
                sheet.write_number(row, 5, applied, f['pct'])
                sheet.write_number(row, 6, current, f['pct'])
                sheet.write_number(row, 7, recalculated, f['money'])
                sheet.write_number(row, 8, booked, f['money'])
                difference = round(recalculated - booked, 2)
                sheet.write_number(row, 9, difference, f['red_money'] if abs(difference) >= 1 else f['money'])
                row += 1

    def _sheet_sales_purchases(self, book, f):
        """F300: sales and purchases of the period, document by document."""
        lines_by_aml = defaultdict(list)
        for line in self._value_lines().filtered(lambda l: l.form_line_id.compute_method in ('concept_base', 'concept_tax')):
            for aml in line.move_line_ids:
                lines_by_aml[aml.id].append(line.code)
        AML = self.env['account.move.line']
        config = self.env['l10n_co.tax.config']._get_config(self.company_id)
        for title, move_types in ((_('Ventas'), ('out_invoice', 'out_refund')), (_('Compras'), ('in_invoice', 'in_refund'))):
            sheet = book.add_worksheet(title)
            sales = title == _('Ventas')
            columns = [_('Documento'), _('Fecha'), _('Tercero'), _('NIT'), _('Tipo de operación'), _('Base'),
                       _('IVA generado') if sales else _('IVA pagado')]
            widths = [18, 11, 34, 14, 36, 16, 15]
            if not sales:
                columns += [_('Clasificación'), _('IVA descontable'), _('IVA no descontable')]
                widths += [20, 15, 15]
            columns.append(_('Renglones'))
            widths.append(16)
            row = self._header(sheet, f, _('%s del periodo (F300)', title), columns, widths)
            base_lines = AML.search(self._base_domain() & self._domain_move_types(move_types))
            for move in base_lines.move_id.sorted(lambda m: (m.date, m.name or '')):
                product_lines = move.invoice_line_ids.filtered(lambda l: l.display_type == 'product')
                vat_lines = move.line_ids.filtered(lambda l: l.tax_line_id.l10n_co_tax_concept_id.tax_kind in (
                    'vat_generated', 'vat_deductible'))
                sign = -1 if move.move_type in REFUND_TYPES else 1
                base = sum(abs(l.balance) for l in product_lines) * sign
                vat = sum(abs(l.balance) for l in vat_lines) * sign
                kinds = ', '.join(sorted(set(product_lines.tax_ids.l10n_co_tax_concept_id.filtered(
                    lambda c: c.tax_kind in ('vat_generated', 'vat_deductible', 'vat_base')).mapped('name')))) or _('Sin impuesto')
                values = [move.name or '', str(move.date), move.partner_id.name or '', move.partner_id.vat or '', kinds]
                for col, text in enumerate(values):
                    sheet.write(row, col, text, f['text'])
                sheet.write_number(row, 5, base, f['money'])
                sheet.write_number(row, 6, vat, f['money'])
                col = 7
                if not sales:
                    classification = ''
                    if config and config.prorate_enabled and vat_lines:
                        kind = self._prorate_kind(vat_lines[0], config)
                        classification = {'taxable': _('Directa a gravadas'), 'excluded': _('Directa a excluidas'),
                                          'common': _('Común')}[kind]
                        non_deductible = vat if kind == 'excluded' else 0.0 if kind == 'taxable' else \
                            vat * (1 - self.prorate_percent / 100)
                    else:
                        non_deductible = 0.0
                    sheet.write(row, 7, classification, f['text'])
                    sheet.write_number(row, 8, vat - non_deductible, f['money'])
                    sheet.write_number(row, 9, non_deductible, f['money'])
                    col = 10
                codes = sorted({code for aml in move.line_ids for code in lines_by_aml.get(aml.id, [])}, key=lambda c: (len(c), c))
                sheet.write(row, col, ', '.join(codes), f['text'])
                row += 1

    def _domain_move_types(self, move_types):
        from odoo.fields import Domain
        return Domain('move_id.move_type', 'in', move_types) & Domain('display_type', '=', 'product')

    def _sheet_prorate(self, book, f):
        sheet = book.add_worksheet(_('Prorrateo'))
        row = self._header(sheet, f, _('Prorrateo del IVA (art. 490 E.T.)'), [_('Concepto'), _('Valor')], [60, 18])
        config = self.env['l10n_co.tax.config']._get_config(self.company_id)
        AML = self.env['account.move.line']
        for label, accounts in ((_('Numerador: ingresos gravados y exentos'), config.prorate_numerator_account_ids),
                                (_('Denominador: ingresos totales'), config.prorate_denominator_account_ids)):
            sheet.write(row, 0, label, f['section'])
            row += 1
            for account in accounts:
                from odoo.fields import Domain
                amount = -sum(AML.search(self._base_domain() & Domain('account_id', '=', account.id)).mapped('balance'))
                sheet.write(row, 0, '%s %s' % (account.code, account.name), f['text'])
                sheet.write_number(row, 1, amount, f['money'])
                row += 1
        for label, value in ((_('Total numerador'), self.prorate_numerator), (_('Total denominador'), self.prorate_denominator),
                             (_('Porcentaje descontable (%)'), self.prorate_percent),
                             (_('IVA directo a gravadas'), self.prorate_direct_taxable_vat),
                             (_('IVA directo a excluidas'), self.prorate_direct_excluded_vat),
                             (_('IVA común'), self.prorate_common_vat), (_('IVA no descontable'), self.prorate_non_deductible)):
            sheet.write(row, 0, label, f['bold'])
            sheet.write_number(row, 1, value, f['bold_money'])
            row += 1
        if self.prorate_move_id:
            sheet.write(row + 1, 0, _('Asiento propuesto: %(name)s (%(state)s)', name=self.prorate_move_id.name,
                                      state=dict(self.prorate_move_id._fields['state'].selection)[self.prorate_move_id.state]), f['text'])

    def _sheet_ica(self, book, f):
        sheet = book.add_worksheet(_('Ingresos por municipio'))
        row = self._header(sheet, f, _('Ingresos por ciudad y cuenta (ICA)'), [_('Ciudad'), _('Cuenta'), _('Ingresos')], [30, 45, 18])
        config = self.env['l10n_co.tax.config']._get_config(self.company_id)
        amls = self.env['account.move.line'].search(self._base_domain(city_filter=False) & self._income_domain(config))
        totals = defaultdict(float)
        for aml in amls:
            totals[(self._effective_city(aml).name or _('Sin ciudad'), '%s %s' % (aml.account_id.code, aml.account_id.name))] += -aml.balance
        for (city, account), amount in sorted(totals.items()):
            sheet.write(row, 0, city, f['text'])
            sheet.write(row, 1, account, f['text'])
            sheet.write_number(row, 2, amount, f['money'])
            row += 1
        row += 1
        for col, head in enumerate([_('CIIU'), _('Ingresos gravables'), _('Tarifa (por mil)'), _('Impuesto'), _('Fuente de la tarifa')]):
            sheet.write(row, col, head, f['head'])
        row += 1
        for activity in self.activity_ids_ica:
            sheet.write(row, 0, activity.classification_id.display_name or '', f['text'])
            sheet.write_number(row, 1, activity.income, f['money'])
            sheet.write_number(row, 2, activity.rate_per_mil, f['pct'])
            sheet.write_number(row, 3, activity.tax, f['money'])
            sheet.write(row, 4, activity.source or '', f['text'])
            row += 1

    def _sheet_off_books(self, book, f):
        sheet = book.add_worksheet(_('Valores fuera de libros'))
        row = self._header(sheet, f, _('Valores que no salen de la contabilidad'), [_('Concepto'), _('Valor'), _('Detalle')], [40, 18, 90])
        year = self.env['l10n_co.tax.year']._get_year(self.year, raise_if_missing=False)
        rows = [
            (_('Saldo a favor anterior'), self.previous_balance,
             _('%(name)s, formulario %(number)s', name=self.previous_return_id.name, number=self.previous_return_id.official_number or '-')
             if self.previous_return_id else _('Sin declaración anterior presentada')),
            (_('UVT del año'), year.uvt if year else 0.0, year.uvt_norm or ''),
            (_('Sanción por extemporaneidad'), self.penalty_amount, self.penalty_detail or ''),
            (_('Intereses moratorios'), self.interest_amount, self.interest_detail or ''),
        ]
        for line in self._value_lines().filtered(lambda l: l.compute_method == 'manual' and l.amount):
            rows.append((_('Renglón %(code)s digitado: %(name)s', code=line.code, name=line.name), line.amount, ''))
        for label, value, detail in rows:
            sheet.write(row, 0, label, f['text'])
            sheet.write_number(row, 1, value or 0.0, f['money'])
            sheet.write(row, 2, detail, f['text'])
            row += 1

    def _sheet_controls(self, book, f):
        sheet = book.add_worksheet(_('Controles'))
        row = self._header(sheet, f, _('Cuadre contra la contabilidad'),
                           [_('Control'), _('Cuentas'), _('Declarado'), _('Contabilidad'), _('Diferencia'), _('Estado'), _('Explicación')],
                           [45, 14, 16, 16, 14, 12, 70])
        for control in self.control_ids:
            values = [control.name, control.account_codes or '']
            for col, text in enumerate(values):
                sheet.write(row, col, text, f['text'])
            sheet.write_number(row, 2, control.declared_amount, f['money'])
            sheet.write_number(row, 3, control.books_amount, f['money'])
            sheet.write_number(row, 4, control.difference, f['red_money'] if control.state == 'error' else f['money'])
            sheet.write(row, 5, dict(control._fields['state'].selection)[control.state], f['text'])
            sheet.write(row, 6, control.explanation or '', f['text'])
            row += 1
            for aml in control.move_line_ids:
                sheet.write(row, 0, '   %s · %s' % (aml.move_id.name or '', aml.name or ''), f['text'])
                sheet.write(row, 1, aml.account_id.code, f['text'])
                sheet.write_number(row, 3, -aml.balance, f['money'])
                row += 1

    def _sheet_observations(self, sheet, f):
        row = self._header(sheet, f, _('Anexo de observaciones'),
                           [_('Severidad'), _('Tipo'), _('Documento'), _('Tercero'), _('Descripción'), _('Cuenta'),
                            _('Concepto causado'), _('Concepto sugerido'), _('Diferencia'), _('Confianza'), _('Explicación'),
                            _('Acción sugerida'), _('Decisión'), _('Motivo')],
                           [12, 26, 16, 30, 36, 26, 28, 28, 14, 10, 60, 24, 12, 40])
        severities, issues, actions = dict(SEVERITIES), dict(ISSUE_TYPES), dict(ACTIONS)
        states = dict(self.env['l10n_co.tax.return.observation']._fields['state'].selection)
        effect_total = defaultdict(float)
        for observation in self.observation_ids:
            values = [severities.get(observation.severity, ''), issues.get(observation.issue_type, ''),
                      observation.move_id.name or '', observation.partner_id.name or '', observation.description or '',
                      '%s %s' % (observation.account_id.code or '', observation.account_id.name or ''),
                      observation.concept_caused_id.name or '', observation.concept_suggested_id.name or '']
            for col, text in enumerate(values):
                sheet.write(row, col, text, f['text'])
            sheet.write_number(row, 8, observation.difference, f['red_money'] if observation.difference else f['money'])
            sheet.write_number(row, 9, observation.confidence, f['pct'])
            for col, text in enumerate([observation.explanation or '', actions.get(observation.suggested_action, ''),
                                        states.get(observation.state, ''), observation.decision_reason or ''], start=10):
                sheet.write(row, col, text, f['text'])
            if observation.state != 'discarded':
                for code, value in json.loads(observation.effect or '{}').items():
                    effect_total[code] += value
            row += 1
        row += 1
        sheet.write(row, 0, _('Efecto por renglón si se aceptan todas las correcciones'), f['bold'])
        row += 1
        for line in self._value_lines().filtered(lambda l: l.amount_corrected != l.amount):
            sheet.write(row, 0, line.code, f['bold'])
            sheet.write(row, 1, line.name, f['text'])
            sheet.write_number(row, 8, line.amount_corrected - line.amount, f['red_money'])
            row += 1

    # ── Anexo de observaciones ───────────────────────────────────────────

    def _render_annex_xlsx(self):
        import xlsxwriter
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {'in_memory': True})
        f = {
            'title': book.add_format({'bold': True, 'font_size': 14, 'font_color': '#714B67'}),
            'head': book.add_format({'bold': True, 'bg_color': '#714B67', 'font_color': 'white', 'border': 1, 'text_wrap': True}),
            'money': book.add_format({'num_format': '#,##0', 'border': 1}),
            'pct': book.add_format({'num_format': '0%', 'border': 1}),
            'text': book.add_format({'border': 1, 'text_wrap': True, 'valign': 'top'}),
            'bold': book.add_format({'bold': True, 'border': 1}),
            'red_money': book.add_format({'num_format': '#,##0', 'border': 1, 'font_color': '#C00000'}),
        }
        self._sheet_observations(book.add_worksheet(_('Observaciones')), f)
        book.close()
        return output.getvalue()

    def _render_annex_pdf(self):
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import landscape, letter
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        output = io.BytesIO()
        doc = SimpleDocTemplate(output, pagesize=landscape(letter), leftMargin=10 * mm, rightMargin=10 * mm,
                                topMargin=12 * mm, bottomMargin=12 * mm, title=_('Anexo de observaciones'))
        small = ParagraphStyle('small', fontName='Helvetica', fontSize=7, leading=8.5)
        head = ParagraphStyle('head', fontName='Helvetica-Bold', fontSize=7, leading=8.5, textColor=colors.white)
        title = ParagraphStyle('title', fontName='Helvetica-Bold', fontSize=13, leading=16, textColor=colors.HexColor('#714B67'))
        sub = ParagraphStyle('sub', fontName='Helvetica', fontSize=8, leading=10, textColor=colors.HexColor('#555555'))
        story = [Paragraph(_('Anexo de observaciones · %s', self.name), title),
                 Paragraph(_('%(company)s · generado el %(date)s por %(user)s. El borrador se calcula con lo contabilizado; '
                             'la columna Diferencia muestra cuánto cambiaría el impuesto si se acepta cada observación.',
                             company=self.company_id.name, date=format_datetime(self.env, fields.Datetime.now()),
                             user=self.env.user.name), sub), Spacer(1, 6)]
        severities, issues, actions = dict(SEVERITIES), dict(ISSUE_TYPES), dict(ACTIONS)
        states = dict(self.env['l10n_co.tax.return.observation']._fields['state'].selection)
        header = [_('Severidad'), _('Documento / tercero'), _('Línea y cuenta'), _('Causado → sugerido'), _('Diferencia'),
                  _('Conf.'), _('Explicación'), _('Acción sugerida'), _('Decisión')]
        data = [[Paragraph(text, head) for text in header]]
        for o in self.observation_ids:
            data.append([
                Paragraph('%s<br/>%s' % (severities.get(o.severity, ''), issues.get(o.issue_type, '')), small),
                Paragraph('%s<br/>%s' % (o.move_id.name or '', o.partner_id.name or ''), small),
                Paragraph('%s<br/>%s %s' % (o.description or '', o.account_id.code or '', o.account_id.name or ''), small),
                Paragraph('%s →<br/>%s' % (o.concept_caused_id.name or '-', o.concept_suggested_id.name or '-'), small),
                Paragraph('{:,.0f}'.format(o.difference).replace(',', '.'), small),
                Paragraph('%d %%' % round(o.confidence * 100), small),
                Paragraph(o.explanation or '', small),
                Paragraph(actions.get(o.suggested_action, ''), small),
                Paragraph('%s<br/>%s' % (states.get(o.state, ''), o.decision_reason or ''), small),
            ])
        table = Table(data, colWidths=[22 * mm, 34 * mm, 40 * mm, 38 * mm, 18 * mm, 11 * mm, 63 * mm, 22 * mm, 23 * mm],
                      repeatRows=1)
        style = [('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#714B67')),
                 ('GRID', (0, 0), (-1, -1), 0.3, colors.HexColor('#BBBBBB')), ('VALIGN', (0, 0), (-1, -1), 'TOP')]
        for index, o in enumerate(self.observation_ids, start=1):
            if o.severity == 'critical' and o.state == 'open':
                style.append(('BACKGROUND', (0, index), (0, index), colors.HexColor('#F8D7DA')))
        table.setStyle(TableStyle(style))
        story += [table, Spacer(1, 10), Paragraph(_('Efecto por renglón si se aceptan todas las correcciones'), title)]
        effect_rows = [[Paragraph(text, head) for text in (_('Renglón'), _('Concepto'), _('Valor contable'),
                                                           _('Valor con correcciones'), _('Diferencia'))]]
        for line in self._value_lines().filtered(lambda l: l.amount_corrected != l.amount):
            effect_rows.append([Paragraph(line.code, small), Paragraph(line.name, small)] + [
                Paragraph('{:,.0f}'.format(value).replace(',', '.'), small)
                for value in (line.amount, line.amount_corrected, line.amount_corrected - line.amount)])
        if len(effect_rows) > 1:
            effect = Table(effect_rows, colWidths=[18 * mm, 120 * mm, 32 * mm, 32 * mm, 28 * mm], repeatRows=1)
            effect.setStyle(TableStyle(style[:3]))
            story.append(effect)
        else:
            story.append(Paragraph(_('Las observaciones no cambian ningún renglón.'), sub))
        doc.build(story)
        return output.getvalue()
