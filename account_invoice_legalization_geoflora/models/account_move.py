from collections import defaultdict

from odoo import api, Command, fields, models, _
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import frozendict


class AccountMove(models.Model):
    _inherit = 'account.move'

    reversion_id = fields.Many2one(
        'account.move', string='Reversión de legalización', copy=False,
        readonly=True, check_company=True, ondelete='restrict')
    legalization_reversal_of_id = fields.Many2one(
        'account.move', string='Factura reversada', copy=False, readonly=True,
        index=True, check_company=True, ondelete='restrict')
    fe_legalizacion_id = fields.Many2one(
        'account.move', string='Factura acumulada de legalización', copy=False, readonly=True,
        index=True, check_company=True, ondelete='restrict')
    invoice_origen_ids = fields.One2many(
        'account.move', 'fe_legalizacion_id', string='Facturas de origen',
        copy=False, readonly=True)
    is_legalization_fe = fields.Boolean('Es factura acumulada de legalización', copy=False, readonly=True)
    legalization_document_type = fields.Selection([
        ('electronic', 'FE de exportación'),
        ('internal', 'Factura acumulada sin FE'),
    ], string='Tipo de acumulación', default='electronic', copy=False, readonly=True)
    legalization_maturity_mode = fields.Selection([
        ('source', 'Según la factura'), ('fe', 'Según el plazo de la factura acumulada'),
    ], string='Vencimiento de cuotas', default='source', copy=False)
    legalization_state = fields.Selection([
        ('pending', 'Pendiente de reversar'),
        ('to_legalize', 'Por legalizar'),
        ('assigned', 'Factura acumulada generada'),
        ('reversal', 'Reversión de legalización'),
        ('fe', 'Factura acumulada de legalización'),
    ], string='Legalización', compute='_compute_legalization_state', store=True, index=True)

    _unique_legalization_reversal = models.Constraint(
        'UNIQUE(legalization_reversal_of_id)',
        'Una factura solo puede tener una reversión de legalización.')

    @api.depends('journal_id.legalization_role', 'state', 'move_type', 'reversion_id',
                 'fe_legalizacion_id', 'is_legalization_fe', 'legalization_reversal_of_id')
    def _compute_legalization_state(self):
        for move in self:
            if move.is_legalization_fe:
                state = 'fe'
            elif move.legalization_reversal_of_id:
                state = 'reversal'
            elif move.fe_legalizacion_id:
                state = 'assigned'
            elif move.reversion_id:
                state = 'to_legalize'
            elif (move.state == 'posted' and move.move_type == 'out_invoice'
                  and move.journal_id.legalization_role == 'invoice'):
                state = 'pending'
            else:
                state = False
            move.legalization_state = state

    @api.depends('legalization_reversal_of_id')
    def _compute_invoice_currency_rate(self):
        super()._compute_invoice_currency_rate()
        for move in self.filtered('legalization_reversal_of_id'):
            move.invoice_currency_rate = move.legalization_reversal_of_id.invoice_currency_rate

    def _get_payment_exchange_rate(self, tdoc='fe'):
        result = super()._get_payment_exchange_rate(tdoc=tdoc)
        if (self.is_legalization_fe and self.legalization_document_type == 'electronic'
                and tdoc == 'fe' and self.currency_id != self.company_currency_id):
            # The connector normally averages rounded product-line ratios.
            # Legalization uses the FE rate consistently for every origin.
            rate = round(1 / self.invoice_currency_rate, 2)
            if not rate:
                raise ValidationError(_('La TRM de la FE debe ser mayor que cero.'))
            result.update(SourceCurrencyBaseRate=rate, CalculationRate=1 / rate)
        return result

    def _legalization_receivable_lines(self):
        return self.line_ids.filtered(lambda l: l.account_id.account_type == 'asset_receivable')

    def _get_webflor_credit_origin_label(self):
        self.ensure_one()
        source = self.reversed_entry_id
        if self.move_type == 'out_refund' and source.is_legalization_fe:
            sale_lines = self.invoice_line_ids.sale_line_ids
            origins = source.invoice_origen_ids
            if sale_lines:
                origins = origins.filtered(lambda origin: bool(origin.invoice_line_ids.sale_line_ids & sale_lines))
            if origins:
                return ' / '.join(origin._legalization_receivable_label() for origin in origins)
        return super()._get_webflor_credit_origin_label()

    def _legalization_receivable_label(self):
        self.ensure_one()
        # Preserve the existing history (orders + FACTURAS + WF), not the FE's
        # concatenated references shared by all its origins.
        labels = list(dict.fromkeys(self._legalization_receivable_lines().mapped('name')))
        label = ' / '.join(value for value in labels if value)
        if not label:
            label = ' - '.join(value for value in (self.invoice_origin, self.name) if value)
        elif self.invoice_origin and self.invoice_origin not in label:
            label = '%s - %s' % (self.invoice_origin, label)
        if self.name and self.name not in label:
            label = '%s - %s' % (label, self.name)
        if self.webflor_invoice_number and self.webflor_invoice_number not in label:
            label += ' (N°%s WF)' % self.webflor_invoice_number
        if self.webflor_invoice_date and '(Fecha WF:' not in label:
            label += ' (Fecha WF: %s)' % self.webflor_invoice_date
        return label

    @api.depends('is_legalization_fe', 'invoice_origen_ids',
                 'invoice_origen_ids.amount_total', 'invoice_origen_ids.invoice_date_due',
                 'legalization_maturity_mode', 'invoice_currency_rate', 'legalization_document_type')
    def _compute_needed_terms(self):
        super()._compute_needed_terms()
        for move in self.filtered(lambda m: m.is_legalization_fe and m.invoice_origen_ids):
            native_terms = move.needed_terms
            if not native_terms:
                continue
            total_currency = sum(v['amount_currency'] for v in native_terms.values())
            total_balance = sum(v['balance'] for v in native_terms.values())
            conversion_rate = None
            if (move.legalization_document_type == 'electronic'
                    and move.currency_id != move.company_currency_id and move.invoice_currency_rate):
                rate = round(1 / move.invoice_currency_rate, 2)
                if move.company_currency_id.is_zero(
                        total_balance - move.company_currency_id.round(total_currency * rate)):
                    conversion_rate = rate
            dates = [k['date_maturity'] for k in native_terms if k.get('date_maturity')]
            fe_maturity = max(dates) if dates else move.invoice_date
            origins = move.invoice_origen_ids.sorted('id')
            remaining_currency, remaining_balance = total_currency, total_balance
            needed = {}
            for index, origin in enumerate(origins):
                last = index == len(origins) - 1
                amount = remaining_currency if last else origin.amount_total
                balance = remaining_balance if last else move.company_currency_id.round(
                    amount * conversion_rate if conversion_rate is not None else
                    (total_balance * amount / total_currency if total_currency else 0))
                maturity = (origin.invoice_date_due if move.legalization_maturity_mode == 'source'
                            else fe_maturity) or move.invoice_date
                key = frozendict(move_id=move.id, date_maturity=fields.Date.to_date(maturity),
                                 discount_date=False, invoice_origen_id=origin.id)
                needed[key] = {
                    'amount_currency': amount, 'balance': balance,
                    'name': origin._legalization_receivable_label(),
                    'account_id': origin._legalization_receivable_lines()[:1].account_id.id,
                    'discount_date': False, 'discount_balance': 0.0,
                    'discount_amount_currency': 0.0,
                }
                remaining_currency -= amount
                remaining_balance -= balance
            move.needed_terms = needed
            move.needed_terms_dirty = True

    def _legalization_check_access(self):
        if not self.env.user.has_group('account.group_account_invoice'):
            raise AccessError(_('Se requieren permisos de facturación para legalizar FACTURAS.'))
        self.check_access('write')

    def _legalization_lock(self):
        self._legalization_check_access()
        if not self:
            raise UserError(_('Seleccione al menos una factura.'))
        self.flush_recordset()
        # Serializes both wizards for the same origins. No caller-supplied SQL.
        self.env.cr.execute('SELECT id FROM account_move WHERE id IN %s ORDER BY id FOR UPDATE',
                            [tuple(self.ids)])
        self.invalidate_recordset()

    def _legalization_validate_sources(self, reversed_required=False):
        self._legalization_check_access()
        if not self or len(self.company_id) != 1:
            raise UserError(_('Seleccione FACTURAS de una misma compañía.'))
        for move in self:
            if (move.move_type != 'out_invoice' or move.state != 'posted'
                    or move.journal_id.legalization_role != 'invoice'
                    or move.journal_id.is_einvoicing or move.is_legalization_fe
                    or move.legalization_reversal_of_id):
                raise UserError(_('%s: solo se permiten facturas publicadas del diario provisional.', move.display_name))
            if move.fe_legalizacion_id:
                raise UserError(_('%s ya está asociado a una factura acumulada de legalización.', move.display_name))
            lines = move._legalization_receivable_lines()
            if not lines or len(lines.account_id) != 1 or move.amount_total <= 0:
                raise UserError(_('%s debe tener un importe positivo y una sola cuenta de cartera.', move.display_name))
            if reversed_required:
                if (not move.reversion_id or move.reversion_id.state != 'posted'
                        or not all(lines.mapped('reconciled'))):
                    raise UserError(_('%s no tiene una reversión publicada y conciliada.', move.display_name))
            else:
                if move.reversion_id or move.reversal_move_ids.filtered(lambda r: r.state != 'cancel'):
                    raise UserError(_('%s ya tiene una reversión o nota crédito.', move.display_name))
                if lines.matched_debit_ids or lines.matched_credit_ids:
                    raise UserError(_('%s tiene pagos o movimientos conciliados. No se puede reversar.', move.display_name))

    def _legalization_check_date(self, date, journal):
        for move in self:
            if move.company_id._get_violated_lock_dates(
                    date, bool(move.line_ids.tax_ids or move.line_ids.tax_line_id), journal):
                raise UserError(_('La fecha %s pertenece a un período bloqueado.', date))

    def _legalization_check_journal(self, journal, roles):
        if (not journal or not journal.active or journal.company_id != self.company_id or journal.type != 'sale'
                or journal.legalization_role not in roles
                or journal.is_einvoicing != (journal.legalization_role == 'fe')):
            raise UserError(_('Seleccione un diario autorizado de la misma compañía.'))

    def action_open_legalization_reverse(self):
        self._legalization_validate_sources()
        return self._legalization_wizard_action('geoflora.invoice.reverse', _('Reversar FACTURAS'))

    def action_open_legalization_fe(self):
        self._legalization_validate_sources(reversed_required=True)
        action = self._legalization_wizard_action('geoflora.invoice.legalize', _('Generar FE acumulada'))
        action['context'].pop('default_journal_id', None)
        action['context']['default_document_type'] = 'electronic'
        return action

    def action_open_legalization_internal(self):
        self._legalization_validate_sources(reversed_required=True)
        action = self._legalization_wizard_action(
            'geoflora.invoice.legalize', _('Generar acumulada interna (sin FE)'))
        action['context']['default_document_type'] = 'internal'
        return action

    def _legalization_wizard_action(self, model, title):
        context = {'default_move_ids': [Command.set(self.ids)],
                   'default_company_id': self.company_id.id}
        if len(self.journal_id) == 1:
            context['default_journal_id'] = self.journal_id.id
        return {'type': 'ir.actions.act_window', 'name': title, 'res_model': model,
                'view_mode': 'form', 'target': 'new',
                'context': context}

    def _legalization_preserve_reversal_amounts(self, reverse):
        """Restore historical amounts after native refund tax recomputation.

        Match accounting components, not just the document total. A changed
        refund account/tax must still fail the neutralization check below.
        Only conversion/rounding-sized differences may be restored.
        """
        self.ensure_one()
        key = lambda line: (line.account_id.id, line.currency_id.id,
                            line.display_type, line.tax_line_id.id)
        original_groups = self.line_ids.filtered('account_id').grouped(key)
        reverse_groups = reverse.line_ids.filtered('account_id').grouped(key)
        if original_groups.keys() != reverse_groups.keys():
            return
        commands = []
        product_count = len(self.invoice_line_ids.filtered(lambda line: line.display_type == 'product'))
        for group, originals in original_groups.items():
            refunds = reverse_groups[group]
            balance_difference = sum(originals.mapped('balance')) + sum(refunds.mapped('balance'))
            currency_difference = sum(originals.mapped('amount_currency')) + sum(refunds.mapped('amount_currency'))
            currency = originals.currency_id
            if self.company_currency_id.is_zero(balance_difference) and currency.is_zero(currency_difference):
                continue
            contributors = max(len(originals), len(refunds), 1)
            if group[2] in ('tax', 'payment_term'):
                contributors += product_count
            currency_limit = currency.rounding * contributors
            rate = 1 if currency == self.company_currency_id else 1 / self.invoice_currency_rate
            balance_limit = currency_limit * rate + self.company_currency_id.rounding * contributors
            if (abs(currency_difference) > currency_limit + 1e-8
                    or abs(balance_difference) > balance_limit + 1e-8):
                # Leave the original validation in charge; never conceal a
                # material difference by rewriting the counterpart.
                return
            last = refunds.sorted('id')[-1]
            commands.append(Command.update(last.id, {
                'balance': self.company_currency_id.round(last.balance - balance_difference),
                'amount_currency': currency.round(last.amount_currency - currency_difference),
            }))
        if commands:
            # This is a reversal of posted history, not a newly priced sale.
            # Preserve both currencies together without rerunning tax/term
            # conversion; normal ORM balance and posting checks remain active.
            reverse.with_context(skip_invoice_sync=True).write({'line_ids': commands})

    def _legalization_reverse(self, date, journal):
        self._legalization_lock()
        self._legalization_validate_sources()
        self._legalization_check_journal(journal, ('invoice', 'reversal'))
        self._legalization_check_date(date, journal)
        reversals = self.env['account.move']
        for move in self:
            reverse = move._reverse_moves([{
                'date': date, 'invoice_date': date, 'journal_id': journal.id,
                'invoice_date_due': date, 'invoice_payment_term_id': False,
                'legalization_reversal_of_id': move.id,
                'invoice_currency_rate': move.invoice_currency_rate,
                'ref': _('Reversión para legalización de %s', move.name),
                'auto_post': 'no',
            }], cancel=False)
            move._legalization_preserve_reversal_amounts(reverse)
            # Check all accounts, not only the receivable: a changed refund tax
            # account must not silently leave a provisional income/tax balance.
            totals = defaultdict(lambda: [0.0, 0.0])
            for line in move.line_ids | reverse.line_ids:
                key = (line.account_id, line.currency_id)
                totals[key][0] += line.balance
                totals[key][1] += line.amount_currency
            if any(not move.company_currency_id.is_zero(balance)
                   or not currency.is_zero(amount)
                   for (_account, currency), (balance, amount) in totals.items()):
                raise UserError(_(
                    '%s: la reversión no neutraliza los importes originales. '
                    'Revise TRM, cuentas e impuestos de devolución.', move.display_name))
            reverse.with_context(move_reverse_cancel=True).action_post()
            if reverse.date != date or not all(move._legalization_receivable_lines().mapped('reconciled')):
                raise UserError(_('%s: no fue posible conciliar la reversión en la fecha indicada.', move.display_name))
            move.reversion_id = reverse
            move.message_post(body=_('Factura reversada para legalización: %s', reverse.name))
            reversals |= reverse
        return reversals

    def _legalization_group_key(self):
        self.ensure_one()
        return (self.partner_id.id, self.currency_id.id, self.fiscal_position_id.id,
                self.invoice_incoterm_id.id)

    def _legalization_create_fe(self, date, journal, maturity_mode, payment_term=False):
        self._legalization_lock()
        self._legalization_validate_sources(reversed_required=True)
        self._legalization_check_journal(journal, ('invoice', 'fe'))
        self._legalization_check_date(date, journal)
        invoices = self.env['account.move']
        for origins in self.grouped(lambda m: m._legalization_group_key()).values():
            first = origins.sorted('id')[0]
            if journal.is_einvoicing and not first.invoice_incoterm_id:
                raise UserError(_('Las facturas deben tener Incoterm para generar una FE de exportación.'))
            commands = []
            for origin in origins.sorted('id'):
                for line in origin.invoice_line_ids.sorted(lambda l: (l.sequence, l.id)):
                    values = line.with_context(include_business_fields=True).copy_data()[0]
                    for field in ('move_id', 'balance', 'amount_currency', 'debit', 'credit',
                                  'reconciled', 'full_reconcile_id'):
                        values.pop(field, None)
                    values.update(sequence=len(commands) + 1,
                                  legalization_source_line_id=line.id,
                                  sale_line_ids=[Command.set(line.sale_line_ids.ids)])
                    commands.append(Command.create(values))
            invoice = self.env['account.move'].with_company(first.company_id).create({
                'move_type': 'out_invoice', 'company_id': first.company_id.id,
                'journal_id': journal.id, 'partner_id': first.partner_id.id,
                'partner_shipping_id': first.partner_shipping_id.id,
                'currency_id': first.currency_id.id, 'invoice_date': date, 'date': date,
                'fiscal_position_id': first.fiscal_position_id.id,
                'invoice_incoterm_id': first.invoice_incoterm_id.id,
                'invoice_user_id': first.invoice_user_id.id,
                'invoice_payment_term_id': payment_term.id if payment_term else False,
                'invoice_date_due': date,
                'invoice_origin': ', '.join(origins.sorted('id').mapped('name')),
                'invoice_line_ids': commands, 'invoice_origen_ids': [Command.link(i) for i in origins.ids],
                'is_legalization_fe': True, 'legalization_maturity_mode': maturity_mode,
                'legalization_document_type': 'electronic' if journal.is_einvoicing else 'internal',
                'fe_type': '02' if journal.is_einvoicing else '01',
                'fe_send_later': bool(journal.is_einvoicing),
            })
            # The explicit creation date initializes native terms. Once the
            # source installments exist, align the header with their last due
            # date (also used by the electronic connector's payment form).
            invoice._compute_invoice_date_due()
            invoice._legalization_align_fe_conversion()
            invoice._legalization_validate_fe()
            invoice.message_post(body=_('Factura acumulada generada desde: %s', invoice.invoice_origin))
            invoices |= invoice
        return invoices

    def _legalization_align_fe_conversion(self):
        """Convert rounded invoice-currency amounts at the rate used by the XML.

        Odoo can convert unrounded tax bases before rounding the foreign tax.
        That is not necessarily round(total_currency * DIAN_rate). Only bounded
        conversion/rounding differences are corrected; USD amounts stay intact.
        """
        for move in self.filtered(lambda m: m.is_legalization_fe
                                  and m.legalization_document_type == 'electronic'
                                  and m.state == 'draft'
                                  and m.currency_id != m.company_currency_id):
            move._legalization_validate_fe(check_conversion=False)
            trm = move._get_payment_exchange_rate()['SourceCurrencyBaseRate']
            currency = move.company_currency_id
            terms = move._legalization_receivable_lines().sorted(
                lambda line: (line.invoice_origen_id.id, line.id))
            details = move.line_ids.filtered(lambda line: line.display_type in ('product', 'tax'))
            products = details.filtered(lambda line: line.display_type == 'product' and line.amount_currency)
            other = move.line_ids - details - terms
            if not products or any(line.balance or line.amount_currency for line in other):
                # Unsupported adjustments must keep the strict original validation.
                continue
            if any(line.currency_id != move.currency_id for line in details | terms):
                continue
            balances = {line.id: currency.round(line.amount_currency * trm) for line in details}
            # Upper bound for foreign rounding on each contributing product/tax
            # plus the difference between the accounting rate and the XML rate.
            raw_trm = 1 / move.invoice_currency_rate
            for line in details:
                contributors = len(products) if line.display_type == 'tax' else 1
                tolerance = (move.currency_id.rounding * trm * contributors
                             + abs(raw_trm - trm) * abs(line.amount_currency)
                             + currency.rounding * (contributors + 1))
                if abs(line.balance - balances[line.id]) > tolerance + 1e-8:
                    raise ValidationError(_(
                        'La diferencia de conversión en %s excede el redondeo permitido. '
                        'Revise la TRM y los importes contables.', line.name))
            expected = currency.round(move.amount_total * trm)
            # Keep the rounding residue on the last product account, never on
            # the tax amount or an arbitrary suspense account.
            last_product = products.sorted(lambda line: (line.sequence, line.id))[-1]
            remainder = currency.round(-expected - sum(balances.values()))
            if abs(remainder) > currency.rounding * (len(details) + 1) + 1e-8:
                raise ValidationError(_('Las líneas de la FE no corresponden a su total en moneda extranjera.'))
            balances[last_product.id] += remainder
            remaining = expected
            for index, line in enumerate(terms):
                balance = remaining if index == len(terms) - 1 else currency.round(line.amount_currency * trm)
                balances[line.id] = balance
                remaining = currency.round(remaining - balance)
            commands = [Command.update(line.id, {'balance': balances[line.id]})
                        for line in details | terms
                        if not currency.is_zero(line.balance - balances[line.id])]
            if commands:
                # A single ORM write retains normal balance checks and term sync.
                move.write({'line_ids': commands})

    def _legalization_validate_fe(self, check_conversion=True):
        for move in self.filtered('is_legalization_fe'):
            origins = move.invoice_origen_ids
            if not origins or move.move_type != 'out_invoice':
                raise ValidationError(_('La factura acumulada debe tener facturas de origen.'))
            if move.legalization_document_type == 'internal':
                if (move.journal_id.legalization_role != 'invoice'
                        or move.journal_id.is_einvoicing):
                    raise ValidationError(_('La acumulación sin FE requiere un diario de FACTURAS no electrónico.'))
            elif (move.journal_id.legalization_role != 'fe' or not move.journal_id.is_einvoicing
                  or move.fe_type != '02' or not move.invoice_incoterm_id):
                raise ValidationError(_('La FE de legalización requiere diario electrónico de exportación e Incoterm.'))
            if any(origin.company_id != move.company_id
                   or origin._legalization_group_key() != move._legalization_group_key()
                   or not origin.reversion_id or origin.reversion_id.state != 'posted'
                   or not all(origin._legalization_receivable_lines().mapped('reconciled'))
                   for origin in origins):
                raise ValidationError(_('Las facturas de origen no corresponden a esta factura acumulada o no están reversadas.'))
            difference = move.currency_id.round(move.amount_total - sum(origins.mapped('amount_total')))
            if abs(difference) > move.currency_id.rounding + 1e-9:
                raise ValidationError(_(
                    'El total de la factura acumulada difiere de sus FACTURAS más de una unidad de redondeo. '
                    'Revise precios, descuentos e impuestos.'))
            terms = move.line_ids.filtered(lambda l: l.display_type == 'payment_term')
            if len(terms) != len(origins) or set(terms.invoice_origen_id.ids) != set(origins.ids):
                raise ValidationError(_('Debe existir exactamente una cuota por factura de origen.'))
            if any(line.amount_currency <= 0 for line in terms):
                raise ValidationError(_('Todas las cuotas de legalización deben ser positivas.'))
            if move.legalization_document_type == 'internal' or not check_conversion:
                # Native accounting conversion applies; there is no DIAN XML to compare.
                continue
            trm = move._get_payment_exchange_rate().get('SourceCurrencyBaseRate', 1)
            expected_balance = move.company_currency_id.round(move.amount_total * trm)
            if not move.company_currency_id.is_zero(expected_balance - sum(terms.mapped('balance'))):
                raise ValidationError(_(
                    'El valor contable de la FE no coincide con su conversión para la DIAN. '
                    'Contabilidad: %(actual)s; conversión DIAN: %(expected)s; TRM: %(rate)s. '
                    'Revise la TRM y los redondeos antes de publicar.',
                    actual=sum(terms.mapped('balance')), expected=expected_balance, rate=trm))

    def _post(self, soft=True):
        self._legalization_align_fe_conversion()
        self._legalization_validate_fe()
        return super()._post(soft=soft)

    def _legalization_check_mutable(self):
        if self.filtered(lambda m: m.reversion_id or m.legalization_reversal_of_id):
            raise UserError(_('No se puede modificar, cancelar ni volver a reversar una factura legalizada o por legalizar.'))

    def button_draft(self):
        self._legalization_check_mutable()
        return super().button_draft()

    def button_cancel(self):
        self._legalization_check_mutable()
        return super().button_cancel()

    def _reverse_moves(self, default_values_list=None, cancel=False):
        self._legalization_check_mutable()
        return super()._reverse_moves(default_values_list=default_values_list, cancel=cancel)

    def write(self, vals):
        if {'state', 'line_ids', 'invoice_line_ids', 'journal_id', 'company_id', 'currency_id',
            'invoice_currency_rate', 'invoice_date', 'date', 'partner_id'} & vals.keys():
            # A newly created reversal still needs to be posted. Once linked from
            # the original, it is protected along with the original document.
            protected = self.filtered(lambda m: m.reversion_id or
                                      (m.legalization_reversal_of_id.reversion_id == m))
            protected._legalization_check_mutable()
        return super().write(vals)
