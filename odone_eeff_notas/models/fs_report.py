# -*- coding: utf-8 -*-
import hashlib
import json
from collections import defaultdict

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_date

from .fs_tools import (
    RESULT_SECTIONS, SECTION_SIGN, FormulaError, eval_formula, format_amount, format_number, format_percent,
    formula_names,
    longest_prefix, match_prefixes, parse_prefixes, render_variables, round_amount, split_name, variation,
)

MAX_PERIODS = 3
PL_ACCOUNT_TYPES = ['income', 'income_other', 'expense', 'expense_other', 'expense_depreciation',
                    'expense_direct_cost']
MONTHS = ['Ene', 'Feb', 'Mar', 'Abr', 'May', 'Jun', 'Jul', 'Ago', 'Sep', 'Oct', 'Nov', 'Dic']
EQUITY_ROWS = [
    ('opening', "Saldo inicial"),
    ('transfer', "Traslado del resultado anterior"),
    ('result', "Resultado del período"),
    ('other', "Otros movimientos"),
    ('closing', "Saldo final"),
]
FRAMEWORK_LABELS = {
    'group1': "las Normas Internacionales de Información Financiera (NIIF plenas, Grupo 1) aceptadas en Colombia",
    'group2': "la NIIF para las PYMES (Grupo 2) aceptada en Colombia",
    'group3': "el marco de contabilidad simplificada para microempresas (Grupo 3)",
}
AMOUNT_FIELDS = ['amount_1', 'amount_2', 'amount_3']
DISPLAY_FIELDS = ['display_1', 'display_2', 'display_3']


class OdoneFsReport(models.Model):
    _name = 'odone.fs.report'
    _description = "Juego de estados financieros"
    _inherit = ['mail.thread']
    _order = 'date_to desc, id desc'

    name = fields.Char(string="Nombre", required=True, tracking=True)
    template_id = fields.Many2one('odone.fs.template', string="Formato", required=True, ondelete='restrict',
                                  tracking=True, index=True)
    company_id = fields.Many2one(related='template_id.company_id', store=True, index=True)
    date_to = fields.Date(string="Fecha de corte", required=True, tracking=True)
    comparative_count = fields.Selection([
        ('0', "Sin comparativo"),
        ('1', "1 comparativo"),
        ('2', "2 comparativos"),
    ], string="Comparativos", required=True, default='1')
    period_ids = fields.One2many('odone.fs.report.period', 'report_id', string="Períodos", copy=True)
    source = fields.Selection([
        ('odoo', "Contabilidad de Odoo"),
        ('excel', "Balance de prueba cargado"),
    ], string="Fuente de saldos", required=True, default='odoo', tracking=True)
    excluded_journal_ids = fields.Many2many(
        'account.journal', string="Diarios excluidos", domain="[('company_id', '=', company_id)]",
        help="P. ej. el diario de cierre anual, para que el estado de resultados no quede en cero.")
    state = fields.Selection([
        ('draft', "Borrador"),
        ('calculated', "Calculado"),
        ('approved', "Aprobado"),
    ], string="Estado", default='draft', required=True, tracking=True, copy=False)
    calculation_date = fields.Datetime(string="Calculado el", readonly=True, copy=False)
    approval_date = fields.Datetime(string="Aprobado el", readonly=True, copy=False)
    approved_by_id = fields.Many2one('res.users', string="Aprobado por", readonly=True, copy=False)

    line_ids = fields.One2many('odone.fs.report.line', 'report_id', string="Líneas", copy=False)
    note_result_ids = fields.One2many('odone.fs.report.note', 'report_id', string="Notas", copy=False)
    issue_ids = fields.One2many('odone.fs.report.issue', 'report_id', string="Validaciones", copy=False)
    balance_ids = fields.One2many('odone.fs.report.balance', 'report_id', string="Balance homologado", copy=False)
    equity_ids = fields.One2many('odone.fs.report.equity', 'report_id', string="Cambios en el patrimonio",
                                 copy=False)
    error_count = fields.Integer(compute='_compute_issue_counts', string="Errores")
    warning_count = fields.Integer(compute='_compute_issue_counts', string="Advertencias")
    period_labels = fields.Json(compute='_compute_period_labels')
    period_1_label = fields.Char(compute='_compute_period_labels')
    period_2_label = fields.Char(compute='_compute_period_labels')
    period_3_label = fields.Char(compute='_compute_period_labels')
    period_count = fields.Integer(compute='_compute_period_labels')

    @api.depends('issue_ids.severity')
    def _compute_issue_counts(self):
        for report in self:
            report.error_count = len(report.issue_ids.filtered(lambda i: i.severity == 'error'))
            report.warning_count = len(report.issue_ids.filtered(lambda i: i.severity == 'warning'))

    @api.depends('period_ids.name', 'period_ids.sequence')
    def _compute_period_labels(self):
        for report in self:
            labels = report._get_periods().mapped('name')
            report.period_labels = labels
            report.period_count = len(labels)
            for index in range(MAX_PERIODS):
                report['period_%s_label' % (index + 1)] = labels[index] if index < len(labels) else False

    @api.onchange('template_id')
    def _onchange_template_id(self):
        if self.template_id:
            self.excluded_journal_ids = self.template_id.excluded_journal_ids

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('template_id') and 'excluded_journal_ids' not in vals:
                template = self.env['odone.fs.template'].browse(vals['template_id'])
                vals['excluded_journal_ids'] = [fields.Command.set(template.excluded_journal_ids.ids)]
        reports = super().create(vals_list)
        reports.filtered(lambda r: not r.period_ids)._generate_periods()
        return reports

    @api.constrains('period_ids')
    def _check_periods(self):
        for report in self:
            if len(report.period_ids) > MAX_PERIODS:
                raise ValidationError(_("Un juego admite máximo %s períodos (corte y 2 comparativos).", MAX_PERIODS))

    def _get_periods(self):
        return self.period_ids.sorted(lambda p: (p.sequence, p.id))[:MAX_PERIODS]

    @api.model
    def _period_label(self, company, date_to):
        fiscal_end = company.compute_fiscalyear_dates(date_to)['date_to']
        if fiscal_end == date_to:
            return str(date_to.year)
        return '%s %s' % (MONTHS[date_to.month - 1], date_to.year)

    def _generate_periods(self):
        """Periods subtracting years from the cut-off date; they can be edited afterwards."""
        for report in self:
            report._check_not_approved()
            report.period_ids.unlink()
            commands = []
            for index in range(int(report.comparative_count) + 1):
                date_to = report.date_to - relativedelta(years=index)
                commands.append(fields.Command.create({
                    'sequence': index,
                    'name': self._period_label(report.company_id, date_to),
                    'date_from': report.company_id.compute_fiscalyear_dates(date_to)['date_from'],
                    'date_to': date_to,
                }))
            report.period_ids = commands

    def action_generate_periods(self):
        self._generate_periods()
        self.state = 'draft'

    def _check_not_approved(self):
        for report in self:
            if report.state == 'approved':
                raise UserError(_("El juego %s está aprobado: vuelva a Borrador para modificarlo.", report.name))

    # ------------------------------------------------------------------
    # Balances
    # ------------------------------------------------------------------

    def _get_balances(self, period):
        """{code: {'name', 'balance' (debit - credit), 'account_id'}} for a period."""
        if self.source == 'excel':
            balances = {}
            for trial in period.trial_ids:
                values = balances.setdefault(trial.account_code, {
                    'name': trial.account_name, 'balance': 0.0, 'account_id': False})
                values['balance'] += trial.balance
            return balances
        return self._get_odoo_balances(period)

    def _get_odoo_balances(self, period):
        """Posted entries of the company: balance accounts up to the cut-off date, result accounts
        from the start date, and the result of previous years added to the undistributed earnings."""
        company = self.company_id
        aml = self.env['account.move.line'].with_company(company)
        domain = [
            ('company_id', '=', company.id),
            ('parent_state', '=', 'posted'),
            ('date', '<=', period.date_to),
        ]
        if self.excluded_journal_ids:
            domain.append(('journal_id', 'not in', self.excluded_journal_ids.ids))
        rows = aml._read_group(
            domain + [('account_id.account_type', 'not in', PL_ACCOUNT_TYPES + ['off_balance'])],
            ['account_id'], ['balance:sum'])
        rows += aml._read_group(
            domain + [('date', '>=', period.date_from), ('account_id.account_type', 'in', PL_ACCOUNT_TYPES)],
            ['account_id'], ['balance:sum'])
        [[previous_result]] = aml._read_group(
            domain + [('date', '<', period.date_from), ('account_id.account_type', 'in', PL_ACCOUNT_TYPES)],
            [], ['balance:sum'])
        balances = {}
        for account, balance in rows:
            account = account.with_company(company)
            values = balances.setdefault(account.code, {'name': account.name, 'balance': 0.0, 'account_id': account.id})
            values['balance'] += balance
        if previous_result:
            Account = self.env['account.account'].with_company(company)
            unaffected = Account.search([
                *Account._check_company_domain(company), ('account_type', '=', 'equity_unaffected')], limit=1)
            if not unaffected:
                raise UserError(_("La compañía no tiene cuenta de ganancias no asignadas (tipo 'Ganancias del año "
                                  "actual') para llevar el resultado de años anteriores no cerrados."))
            values = balances.setdefault(unaffected.code, {
                'name': unaffected.name, 'balance': 0.0, 'account_id': unaffected.id})
            values['balance'] += previous_result
        return balances

    # ------------------------------------------------------------------
    # Calculation
    # ------------------------------------------------------------------

    def action_calculate(self):
        for report in self:
            report._check_not_approved()
            report._calculate()
            report.write({'state': 'calculated', 'calculation_date': fields.Datetime.now()})
        return True

    def _calculate(self):
        self.ensure_one()
        engine = _Engine(self)
        engine.run()
        self._store_results(engine)

    def _store_results(self, engine):
        self.line_ids.unlink()
        self.issue_ids.unlink()
        self.balance_ids.unlink()
        self.equity_ids.unlink()
        self.env['odone.fs.report.balance'].create(engine.balance_vals)
        self.env['odone.fs.report.line'].create(engine.line_vals)
        self.env['odone.fs.report.equity'].create(engine.equity_vals)
        self.env['odone.fs.report.issue'].create(engine.issue_vals)
        self._store_notes(engine.note_results)

    def _store_notes(self, note_results):
        existing = {result.note_id.id: result for result in self.note_result_ids}
        to_keep = self.env['odone.fs.report.note']
        Detail = self.env['odone.fs.report.note.detail']
        for data in note_results:
            result = existing.get(data['note_id'])
            details = data.pop('details')
            base_text = data.pop('base_text')
            signature = data['signature']
            if result:
                vals = dict(data, base_text=base_text)
                if not result.locked:
                    if result.text_source == 'ai':
                        vals['ai_outdated'] = result.ai_signature != signature
                    else:
                        vals.update(text=base_text, text_source='base')
                result.with_context(odone_fs_engine=True).write(vals)
                result.detail_ids.unlink()
            else:
                result = self.env['odone.fs.report.note'].with_context(odone_fs_engine=True).create(
                    dict(data, report_id=self.id, base_text=base_text, text=base_text, text_source='base'))
            Detail.create([dict(detail, report_note_id=result.id) for detail in details])
            to_keep |= result
        (self.note_result_ids - to_keep).unlink()

    def action_draft(self):
        self.write({'state': 'draft', 'approval_date': False, 'approved_by_id': False})

    def action_approve(self):
        for report in self:
            if report.state != 'calculated':
                raise UserError(_("Calcule el juego antes de aprobarlo."))
            if report.error_count:
                raise UserError(_(
                    "No se puede aprobar: hay %s error(es) de validación. Corríjalos en la homologación o en las "
                    "fórmulas y vuelva a calcular.", report.error_count))
            report.write({'state': 'approved', 'approval_date': fields.Datetime.now(),
                          'approved_by_id': self.env.uid})
            attachments = report._attach_outputs()
            report.message_post(body=_("Juego aprobado. Se adjuntan el PDF y el Excel."),
                                attachment_ids=attachments.ids)
        return True

    def _attach_outputs(self):
        self.ensure_one()
        pdf, __ = self.env['ir.actions.report']._render_qweb_pdf('odone_eeff_notas.action_report_fs', self.ids)
        return self.env['ir.attachment'].create([
            {'name': '%s.pdf' % self._output_name(), 'raw': pdf, 'res_model': self._name, 'res_id': self.id,
             'mimetype': 'application/pdf'},
            {'name': '%s.xlsx' % self._output_name(), 'raw': self._generate_xlsx(), 'res_model': self._name,
             'res_id': self.id,
             'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'},
        ])

    def _output_name(self):
        return 'EEFF %s %s' % (self.company_id.name, self.date_to)

    def action_print_pdf(self):
        self._check_calculated()
        return self.env.ref('odone_eeff_notas.action_report_fs').report_action(self)

    def action_export_xlsx(self):
        self._check_calculated()
        attachment = self.env['ir.attachment'].create({
            'name': '%s.xlsx' % self._output_name(),
            'raw': self._generate_xlsx(),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        return {
            'type': 'ir.actions.act_url',
            'url': '/web/content/%s?download=true' % attachment.id,
            'target': 'self',
        }

    def _check_calculated(self):
        for report in self:
            if report.state == 'draft':
                raise UserError(_("Calcule el juego %s antes de generar el PDF o el Excel.", report.name))

    def _generate_xlsx(self):
        from .fs_xlsx import generate_xlsx  # noqa: PLC0415
        return generate_xlsx(self)

    def action_open_import_balance(self):
        self.ensure_one()
        self._check_not_approved()
        return {
            'type': 'ir.actions.act_window',
            'name': _("Cargar balance de prueba"),
            'res_model': 'odone.fs.import.balance',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_report_id': self.id},
        }

    def action_ai_write_notes(self):
        self.ensure_one()
        notes = self.note_result_ids.filtered(lambda n: n.visible and n.note_id.ai_enabled and not n.locked)
        return notes._ai_write()

    # ------------------------------------------------------------------
    # Presentation
    # ------------------------------------------------------------------

    def _scale(self):
        return int(self.template_id.scale or 1)

    def _fmt(self, value):
        """Amounts already in presentation units (display fields)."""
        return format_amount(value)

    def _date_text(self, date):
        return format_date(self.env, date, lang_code=self.env.lang, date_format='d \'de\' MMMM \'de\' y')

    def _statement_heading(self, statement, periods):
        dates = [self._date_text(period.date_to) for period in periods]
        joined = dates[0] if len(dates) == 1 else '%s y %s' % (', '.join(dates[:-1]), dates[-1])
        if statement.statement_type == 'balance':
            return _("Al %s", joined)
        return _("Por los períodos terminados el %s", joined)

    def _statement_periods(self, statement):
        periods = self._get_periods()
        if statement.statement_type in ('equity', 'cashflow') and len(periods) > 1:
            return periods[:-1]
        return periods

    def _get_presentation_data(self):
        """Structure shared by the PDF and the Excel output."""
        self.ensure_one()
        template = self.template_id
        periods = self._get_periods()
        statements = []
        for statement in template.statement_ids.filtered('active'):
            shown = self._statement_periods(statement)
            show_variation = template.show_variation and len(shown) > 1
            data = {
                'statement': statement,
                'title': statement.name,
                'reference': statement.ifrs_reference if statement.show_reference else False,
                'heading': self._statement_heading(statement, shown),
                'periods': [period.name for period in shown],
                'show_variation': show_variation,
                'lines': [],
                'equity': False,
            }
            if statement.statement_type == 'equity':
                data['equity'] = self._get_equity_matrix(statement, shown)
            else:
                for line in self.line_ids.filtered(lambda l: l.statement_id == statement and l.visible):
                    values = [line[DISPLAY_FIELDS[index]] for index in range(len(shown))]
                    is_value = line.line_type not in ('title', 'blank')
                    difference, percent = variation(values[0], values[1]) if show_variation else (None, None)
                    data['lines'].append({
                        'name': line.name,
                        'style': line.style,
                        'indent': line.indent,
                        'line_type': line.line_type,
                        'notes': line.note_numbers or '',
                        'values': values if is_value else [None] * len(shown),
                        'formatted': [self._fmt(v) if is_value else '' for v in values],
                        'variation': self._fmt(difference) if is_value and show_variation else '',
                        'variation_pct': format_percent(percent) if is_value and show_variation else '',
                        'raw_variation': difference if is_value else None,
                        'raw_variation_pct': percent if is_value else None,
                    })
            statements.append(data)
        notes = []
        for note in self.note_result_ids.filtered('visible').sorted(lambda n: (n.display_number, n.id)):
            period_count = len(periods)
            show_variation = template.show_variation and note.note_id.show_variation and period_count > 1
            details = []
            if note.note_type == 'figures' and note.note_id.show_detail:
                for detail in note.detail_ids:
                    values = [detail[DISPLAY_FIELDS[index]] for index in range(period_count)]
                    difference, percent = variation(values[0], values[1]) if period_count > 1 else (None, None)
                    details.append({
                        'label': detail.name,
                        'values': values,
                        'formatted': [self._fmt(v) for v in values],
                        'variation': self._fmt(difference) if show_variation else '',
                        'variation_pct': format_percent(percent) if show_variation else '',
                        'raw_variation': difference,
                        'raw_variation_pct': percent,
                    })
            totals = [note[DISPLAY_FIELDS[index]] for index in range(period_count)]
            difference, percent = variation(totals[0], totals[1]) if period_count > 1 else (None, None)
            notes.append({
                'record': note,
                'number': note.display_number,
                'title': note.title,
                'text': note.text,
                'policy': note.note_id.policy,
                'figures': note.note_type == 'figures',
                'details': details,
                'totals': totals,
                'formatted_totals': [self._fmt(v) for v in totals],
                'show_variation': show_variation,
                'variation': self._fmt(difference) if show_variation else '',
                'variation_pct': format_percent(percent) if show_variation else '',
                'raw_variation': difference,
                'raw_variation_pct': percent,
            })
        return {
            'report': self,
            'company': self.company_id,
            'template': template,
            'scale_label': dict(template._fields['scale'].selection).get(template.scale),
            'currency_legend': self._currency_legend(),
            'periods': [period.name for period in periods],
            'statements': statements,
            'notes': notes,
            'signatures': self._get_signatures(),
        }

    def _currency_legend(self):
        """'Cifras expresadas en pesos colombianos' -> '... en miles de pesos colombianos' when presented in thousands."""
        template = self.template_id
        legend = template.currency_legend or ''
        if template.scale == '1':
            return legend
        unit = {'1000': _("miles de pesos"), '1000000': _("millones de pesos")}[template.scale]
        if 'pesos' in legend and unit not in legend:
            return legend.replace('pesos', unit, 1)
        return '%s (%s)' % (legend, unit) if legend else unit.capitalize()

    def _get_signatures(self):
        template = self.template_id
        signatures = []
        if template.legal_rep_name:
            signatures.append({'name': template.legal_rep_name, 'role': _("Representante legal"), 'tp': ''})
        if template.accountant_name:
            signatures.append({'name': template.accountant_name, 'role': _("Contador"),
                               'tp': _("T.P. %s", template.accountant_tp) if template.accountant_tp else ''})
        if template.auditor_name:
            signatures.append({'name': template.auditor_name, 'role': _("Revisor fiscal"),
                               'tp': _("T.P. %s", template.auditor_tp) if template.auditor_tp else ''})
        return signatures

    def _get_equity_matrix(self, statement, shown):
        cells = self.equity_ids.filtered(lambda c: c.statement_id == statement)
        columns = []
        for cell in cells.sorted(lambda c: (c.column_sequence, c.id)):
            if cell.statement_line_id not in [column['line'] for column in columns]:
                columns.append({'line': cell.statement_line_id, 'label': cell.column_label})
        # components in zero in every period are not presented
        columns = [column for column in columns if any(
            round_amount(cell.display) for cell in cells if cell.statement_line_id == column['line'])]
        blocks = []
        for index, period in enumerate(shown):
            rows = []
            for row_type, label in EQUITY_ROWS:
                values = []
                for column in columns:
                    cell = cells.filtered(lambda c: c.period_index == index and c.row_type == row_type
                                          and c.statement_line_id == column['line'])[:1]
                    values.append(cell.display if cell else 0.0)
                total = sum(values)
                rows.append({
                    'label': label,
                    'row_type': row_type,
                    'values': values + [total],
                    'formatted': [self._fmt(v) for v in values + [total]],
                })
            blocks.append({'period': period.name, 'rows': rows})
        return {'columns': [column['label'] for column in columns] + [_("Total")], 'blocks': blocks}


class _Engine:
    """Calculation of a financial statements set: everything in memory, stored at the end."""

    def __init__(self, report):
        self.report = report
        self.env = report.env
        self.template = report.template_id
        self.periods = report._get_periods()
        self.n = len(self.periods)
        self.scale = report._scale()
        self.round_lines = self.template.rounding_method == 'line' and self.scale != 1
        self.issue_vals, self.balance_vals, self.line_vals, self.equity_vals, self.note_results = [], [], [], [], []
        self._equity_cells = {}

    def issue(self, severity, category, message, **values):
        self.issue_vals.append(dict(values, report_id=self.report.id, severity=severity, category=category,
                                    name=message))

    def run(self):
        if not self.n:
            raise UserError(self.env._("El juego no tiene períodos."))
        if not self.template.mapping_ids:
            raise UserError(self.env._("El formato %s no tiene homologación.", self.template.name))
        self._load_accounts()
        self._compute_lines()
        self._compute_notes()
        self._compute_equity()
        self._compute_checks()
        self._quality_checks()

    # accounts and mapping

    def _load_accounts(self):
        balances = [self.report._get_balances(period) for period in self.periods]
        if self.report.source == 'excel':
            for period, period_balances in zip(self.periods, balances):
                if not period_balances:
                    self.issue('error', 'source', self.env._("El período %s no tiene balance de prueba cargado.", period.name),
                               period_label=period.name)
        by_prefix = {mapping.code: mapping for mapping in self.template.mapping_ids}
        Account = self.env['account.account'].with_company(self.report.company_id)
        self.unaffected_account_id = Account.search([
            *Account._check_company_domain(self.report.company_id), ('account_type', '=', 'equity_unaffected')],
            limit=1).id
        self.accounts = []  # (code, name, account_id, mapping, [balance per period])
        codes = sorted(set().union(*balances))
        for code in codes:
            entries = [period_balances.get(code) for period_balances in balances]
            name = next(entry['name'] for entry in entries if entry)
            account_id = next((entry['account_id'] for entry in entries if entry and entry['account_id']), False)
            amounts = [entry['balance'] if entry else 0.0 for entry in entries]
            mapping = longest_prefix(code, by_prefix)
            if not mapping:
                message = self.env._("Cuenta sin homologar: %(code)s %(name)s", code=code, name=name)
                if account_id and account_id == self.unaffected_account_id:
                    message += self.env._(" (ganancias no asignadas de Odoo: homológuela a resultados acumulados)")
                for period, amount in zip(self.periods, amounts):
                    if abs(amount) >= 0.005:
                        self.issue('error', 'unmapped', message, account_code=code, account_name=name, amount=amount,
                                   period_label=period.name)
            self.accounts.append((code, name, account_id, mapping, amounts))

        self.class_natural = [defaultdict(float) for __ in range(self.n)]
        self.note_natural = [defaultdict(float) for __ in range(self.n)]
        self.result = [0.0] * self.n
        for code, name, account_id, mapping, amounts in self.accounts:
            sign = SECTION_SIGN.get(mapping.classification_id.section, 1) if mapping else 1
            naturals = [amount * sign for amount in amounts]
            if mapping:
                for index in range(self.n):
                    self.class_natural[index][mapping.classification_id.id] += naturals[index]
                    if mapping.note_id:
                        self.note_natural[index][mapping.note_id.id] += naturals[index]
                    if mapping.classification_id.section in RESULT_SECTIONS:
                        self.result[index] -= amounts[index]
            if any(abs(amount) >= 0.005 for amount in amounts):
                vals = {
                    'report_id': self.report.id,
                    'account_code': code,
                    'account_name': name,
                    'account_id': account_id,
                    'mapping_id': mapping.id if mapping else False,
                    'classification_id': mapping.classification_id.id if mapping else False,
                    'note_id': mapping.note_id.id if mapping and mapping.note_id else False,
                    'detail': mapping.detail if mapping else False,
                }
                for index in range(self.n):
                    vals['balance_%s' % (index + 1)] = amounts[index]
                    vals['natural_%s' % (index + 1)] = naturals[index]
                self.balance_vals.append(vals)

    # statement lines

    def _leaf_values(self, line):
        sign = int(line.sign)
        if line.line_type == 'classification':
            ids = line.classification_ids.ids
            return [sum(self.class_natural[index][cid] for cid in ids) * sign for index in range(self.n)]
        if line.line_type == 'prefix':
            include, exclude = parse_prefixes(line.prefixes)
            values = [0.0] * self.n
            for code, __, __, __, amounts in self.accounts:
                if match_prefixes(code, include, exclude):
                    for index in range(self.n):
                        values[index] += amounts[index]
            return [value * sign for value in values]
        if line.line_type == 'result':
            return [value * sign for value in self.result]
        return [None] * self.n

    def _evaluate(self, lines, leaves, report_errors):
        """Values per line and period; formulas are evaluated once all their codes have a value,
        regardless of the order of the statements."""
        by_code = {line.code: line for line in lines if line.code}
        values = [dict() for __ in range(self.n)]
        result = {}
        pending = []
        for line in lines:
            if line.line_type != 'formula':
                result[line.id] = list(leaves[line.id])
                if line.code:
                    for index in range(self.n):
                        values[index][line.code] = leaves[line.id][index]
                continue
            names = formula_names(line.formula)
            missing = sorted({split_name(name)[0] for name in names} - set(by_code))
            if missing:
                result[line.id] = [None] * self.n
                if line.code:
                    for index in range(self.n):
                        values[index][line.code] = None
                if report_errors:
                    self.issue('error', 'formula', self.env._(
                        "Fórmula sin resolver en %(line)s (%(statement)s): no existen los códigos %(codes)s",
                        line=line.code or line.name, statement=line.statement_id.code, codes=', '.join(missing)))
                continue
            result[line.id] = [None] * self.n
            pending += [(line, index, names) for index in range(self.n)]

        while pending:
            progress, still = False, []
            for line, index, names in pending:
                context, ready, empty = {}, True, False
                for name in names:
                    code, previous = split_name(name)
                    source_index = index + 1 if previous else index
                    if source_index >= self.n:
                        empty = True
                        break
                    if code not in values[source_index]:
                        ready = False
                        break
                    value = values[source_index][code]
                    if value is None:
                        empty = True
                        break
                    context[name] = value
                if not ready:
                    still.append((line, index, names))
                    continue
                value = None if empty else eval_formula(line.formula, context)
                if value is not None and int(line.sign) == -1:
                    value = -value
                result[line.id][index] = value
                if line.code:
                    values[index][line.code] = value
                progress = True
            pending = still
            if not progress:
                if report_errors:
                    for line in {line for line, __, __ in pending}:
                        self.issue('error', 'formula', self.env._(
                            "Fórmula sin resolver en %(line)s: depende de sí misma o de una fórmula que no se "
                            "puede calcular.", line=line.code or line.name))
                break
        return result, values

    def _compute_lines(self):
        statements = self.template.statement_ids.filtered('active')
        lines = statements.line_ids
        leaves = {line.id: self._leaf_values(line) for line in lines}
        self.line_values, self.code_values = self._evaluate(lines, leaves, report_errors=True)
        if self.round_lines:
            display_leaves = {line_id: [round_amount(v, self.scale) for v in values]
                              for line_id, values in leaves.items()}
            display, __ = self._evaluate(lines, display_leaves, report_errors=False)
            self.display_values = {line_id: [round_amount(v) for v in values] for line_id, values in display.items()}
        else:
            self.display_values = {line_id: [round_amount(v, self.scale) for v in values]
                                   for line_id, values in self.line_values.items()}

        # notes referenced by each classification
        self.class_notes = defaultdict(set)
        for mapping in self.template.mapping_ids:
            if mapping.note_id:
                self.class_notes[mapping.classification_id.id].add(mapping.note_id)
        for classification in self.template.classification_ids:
            notes = self.class_notes.get(classification.id)
            if notes and len(notes) > 1:
                self.issue('warning', 'note', self.env._(
                    "La clasificación %(classification)s está homologada a varias notas (%(notes)s): "
                    "la columna Nota mostrará todas.", classification=classification.name,
                    notes=', '.join(str(number) for number in sorted(note.number for note in notes))))
        self.line_notes = {}
        for line in lines:
            if line.note_id:
                notes = [line.note_id]
            elif line.line_type == 'classification':
                notes = sorted({note for cid in line.classification_ids.ids for note in self.class_notes.get(cid, ())},
                               key=lambda note: note.number)
            else:
                notes = []
            self.line_notes[line.id] = notes
        self.lines = lines
        self.statements = statements

    def _shown_count(self, statement):
        if statement.statement_type in ('equity', 'cashflow') and self.n > 1:
            return self.n - 1
        return self.n

    # notes

    def _compute_notes(self):
        report, template = self.report, self.template
        company = report.company_id
        details_by_note = defaultdict(dict)
        for code, name, __, mapping, amounts in self.accounts:
            if not mapping or not mapping.note_id:
                continue
            note = mapping.note_id
            sign = SECTION_SIGN.get(mapping.classification_id.section, 1)
            if note.by_account:
                key, label, order = code, '%s %s' % (code, name), (mapping.detail_sequence, code)
            else:
                label = mapping.detail or mapping.classification_id.name
                key, order = label, (mapping.detail_sequence, label)
            entry = details_by_note[note.id].setdefault(key, {'label': label, 'order': order, 'amounts': [0.0] * self.n})
            entry['order'] = min(entry['order'], order)
            for index in range(self.n):
                entry['amounts'][index] += amounts[index] * sign

        visible_notes = []
        prepared = {}
        for note in template.note_ids.sorted(lambda n: (n.number, n.id)):
            totals = [self.note_natural[index].get(note.id, 0.0) for index in range(self.n)]
            details = sorted(details_by_note.get(note.id, {}).values(), key=lambda d: d['order'])
            is_zero = all(round_amount(total, self.scale) == 0 for total in totals) and all(
                round_amount(amount, self.scale) == 0 for detail in details for amount in detail['amounts'])
            visible = note.note_type == 'narrative' or not (note.hide_if_zero and is_zero)
            prepared[note.id] = (note, totals, details, visible)
            if visible:
                visible_notes.append(note)
        self.note_numbers = {
            note.id: (index + 1 if template.renumber_notes else note.number)
            for index, note in enumerate(visible_notes)
        }

        # statement lines with the final note numbers
        references = defaultdict(list)
        for line in self.lines:
            numbers = []
            for note in self.line_notes[line.id]:
                if note.id in self.note_numbers:
                    numbers.append(self.note_numbers[note.id])
                    if line.visible and line.line_type != 'formula':
                        references[note.id].append(line.name)
            self.line_notes[line.id] = numbers
        self._build_line_vals()

        labels = [period.name for period in self.periods]
        for note_id, (note, totals, details, visible) in prepared.items():
            display_details = []
            for sequence, detail in enumerate(details, 1):
                raw = detail['amounts']
                display = [round_amount(value, self.scale) for value in raw]
                difference, percent = variation(display[0], display[1]) if self.n > 1 else (None, None)
                vals = {'sequence': sequence, 'name': detail['label'], 'variation': difference,
                        'variation_pct': percent}
                for index in range(self.n):
                    vals[AMOUNT_FIELDS[index]] = raw[index]
                    vals[DISPLAY_FIELDS[index]] = display[index]
                display_details.append(vals)
            if self.round_lines and display_details:
                display_totals = [sum(d[DISPLAY_FIELDS[index]] for d in display_details) for index in range(self.n)]
            else:
                display_totals = [round_amount(total, self.scale) for total in totals]
            difference, percent = variation(display_totals[0], display_totals[1]) if self.n > 1 else (None, None)
            variables = {
                'empresa': report.company_id.name,
                'nit': company.vat or '',
                'marco': FRAMEWORK_LABELS.get(template.framework, ''),
                'fecha_corte': format_date(report.env, report.date_to, date_format='dd/MM/yyyy'),
                'periodo_actual': labels[0],
                'periodo_anterior': labels[1] if self.n > 1 else '',
                'total_actual': format_amount(display_totals[0]),
                'total_anterior': format_amount(display_totals[1]) if self.n > 1 else '',
                'variacion': format_amount(difference) if difference is not None else '',
                'variacion_pct': ('%s%%' % format_number(percent, 1)) if percent is not None else '',
            }
            vals = {
                'note_id': note.id,
                'display_number': self.note_numbers.get(note.id, note.number),
                'title': note.title,
                'note_type': note.note_type,
                'visible': visible,
                'referenced_in': ', '.join(dict.fromkeys(references.get(note.id, []))),
                'variation': difference,
                'variation_pct': percent,
                'details': display_details,
                'base_text': render_variables(note.base_text, variables) or False,
                'signature': hashlib.sha1(json.dumps([round(t, 2) for t in totals]).encode()).hexdigest(),
            }
            for index in range(self.n):
                vals[AMOUNT_FIELDS[index]] = totals[index]
                vals[DISPLAY_FIELDS[index]] = display_totals[index]
            self.note_results.append(vals)

    def _build_line_vals(self):
        for statement in self.statements:
            shown = self._shown_count(statement)
            for line in statement.line_ids:
                raw = self.line_values[line.id]
                display = self.display_values[line.id]
                hidden_zero = line.hide_if_zero and all(not value for value in display[:shown])
                difference, percent = variation(display[0], display[1]) if shown > 1 else (None, None)
                vals = {
                    'report_id': self.report.id,
                    'statement_id': statement.id,
                    'statement_line_id': line.id,
                    'sequence': statement.sequence * 10000 + line.sequence,
                    'name': line.name,
                    'code': line.code,
                    'line_type': line.line_type,
                    'style': line.style,
                    'indent': line.indent,
                    'note_numbers': ', '.join(str(number) for number in self.line_notes[line.id]),
                    'visible': line.visible and not hidden_zero,
                    'variation': difference,
                    'variation_pct': percent,
                }
                for index in range(self.n):
                    vals[AMOUNT_FIELDS[index]] = raw[index] if raw[index] is not None else 0.0
                    vals[DISPLAY_FIELDS[index]] = display[index] if display[index] is not None else 0.0
                self.line_vals.append(vals)

    # statement of changes in equity

    def _compute_equity(self):
        for statement in self.statements.filtered(lambda s: s.statement_type == 'equity'):
            columns = statement.line_ids.filtered(lambda l: l.equity_role and l.visible)
            result_line = columns.filtered(lambda l: l.equity_role == 'result')[:1]
            retained_line = columns.filtered(lambda l: l.equity_role == 'retained')[:1]
            for index in range(min(self._shown_count(statement), self.n - 1)):
                for values_kind, values in (('amount', self.line_values), ('display', self.display_values)):
                    previous_result = (values[result_line.id][index + 1] or 0.0) if result_line else 0.0
                    for column in columns:
                        opening = values[column.id][index + 1] or 0.0
                        closing = values[column.id][index] or 0.0
                        transfer = 0.0
                        if retained_line:
                            if column == result_line:
                                transfer = -previous_result
                            elif column == retained_line:
                                transfer = previous_result
                        period_result = closing if column == result_line else 0.0
                        rows = {
                            'opening': opening,
                            'transfer': transfer,
                            'result': period_result,
                            'other': closing - opening - transfer - period_result,
                            'closing': closing,
                        }
                        for row_type, amount in rows.items():
                            cell = self._equity_cells.setdefault((statement.id, index, row_type, column.id), {
                                'report_id': self.report.id, 'statement_id': statement.id,
                                'period_index': index, 'period_label': self.periods[index].name,
                                'row_type': row_type, 'statement_line_id': column.id,
                                'column_label': column.name, 'column_sequence': column.sequence,
                            })
                            cell[values_kind] = amount
        self.equity_vals = list(self._equity_cells.values())

    # checks

    def _compute_checks(self):
        values = self.code_values
        for check in self.template.check_ids:
            for index, period in enumerate(self.periods):
                sides, missing, empty = [], set(), False
                for expression in (check.left_expr, check.right_expr):
                    try:
                        names = formula_names(expression)
                    except FormulaError:
                        names = set()
                    context = {}
                    for name in names:
                        code, previous = split_name(name)
                        source_index = index + 1 if previous else index
                        if code not in values[0]:
                            missing.add(code)
                        elif source_index >= self.n or values[source_index].get(code) is None:
                            empty = True
                        else:
                            context[name] = values[source_index][code]
                    sides.append((expression, context))
                if missing:
                    if index == 0:
                        self.issue('error', 'formula', self.env._(
                            "Fórmula sin resolver en la validación %(check)s: no existen los códigos %(codes)s",
                            check=check.name, codes=', '.join(sorted(missing))), check_id=check.id)
                    break
                if empty:
                    continue
                left = eval_formula(*sides[0])
                right = eval_formula(*sides[1])
                difference = left - right
                ok = abs(difference) <= (check.tolerance or 0.0)
                self.issue('ok' if ok else check.severity, 'check',
                           check.name if ok else self.env._("%(check)s: diferencia de %(difference)s",
                                                   check=check.name, difference=format_amount(difference)),
                           check_id=check.id, period_label=period.name, left_value=left, right_value=right,
                           amount=difference)

    def _quality_checks(self):
        report = self.report
        if report.source == 'odoo':
            lock_date = report.company_id.fiscalyear_lock_date
            if not lock_date or lock_date < report.date_to:
                self.issue('warning', 'lock', self.env._(
                    "La contabilidad no está bloqueada al %s: las cifras pueden cambiar si se registran asientos "
                    "en el período. Configure la fecha de bloqueo antes de aprobar.",
                    format_date(self.env, report.date_to)))
        unused = self.template.mapping_ids.filtered(lambda m: not m.classification_id)
        for mapping in unused:
            self.issue('error', 'unmapped', self.env._("La homologación %s no tiene clasificación.", mapping.code))


class OdoneFsReportPeriod(models.Model):
    _name = 'odone.fs.report.period'
    _description = "Período de un juego de EEFF"
    _order = 'report_id, sequence, id'

    report_id = fields.Many2one('odone.fs.report', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer(string="Orden", default=0, help="0 es el período actual.")
    name = fields.Char(string="Etiqueta", required=True)
    date_from = fields.Date(string="Fecha inicial", required=True,
                            help="Las cuentas de resultado se toman desde esta fecha.")
    date_to = fields.Date(string="Fecha de corte", required=True)
    trial_ids = fields.One2many('odone.fs.report.trial', 'period_id', string="Balance cargado")
    trial_count = fields.Integer(compute='_compute_trial_count', string="Cuentas cargadas")
    trial_file_name = fields.Char(string="Archivo cargado", readonly=True)

    @api.depends('trial_ids')
    def _compute_trial_count(self):
        for period in self:
            period.trial_count = len(period.trial_ids)

    @api.constrains('date_from', 'date_to')
    def _check_dates(self):
        for period in self:
            if period.date_from > period.date_to:
                raise ValidationError(_("La fecha inicial del período %s es posterior al corte.", period.name))


class OdoneFsReportTrial(models.Model):
    _name = 'odone.fs.report.trial'
    _description = "Balance de prueba cargado"
    _order = 'period_id, account_code'

    period_id = fields.Many2one('odone.fs.report.period', required=True, ondelete='cascade', index=True)
    account_code = fields.Char(string="Cuenta", required=True)
    account_name = fields.Char(string="Nombre")
    balance = fields.Float(string="Saldo (débito − crédito)")


class OdoneFsReportLine(models.Model):
    _name = 'odone.fs.report.line'
    _description = "Línea calculada de estado financiero"
    _order = 'report_id, sequence, id'

    report_id = fields.Many2one('odone.fs.report', required=True, ondelete='cascade', index=True)
    statement_id = fields.Many2one('odone.fs.statement', string="Estado", ondelete='cascade')
    statement_code = fields.Char(related='statement_id.code', string="Estado ")
    statement_line_id = fields.Many2one('odone.fs.statement.line', string="Línea del formato", ondelete='cascade')
    sequence = fields.Integer()
    name = fields.Char(string="Concepto")
    code = fields.Char(string="Código")
    line_type = fields.Selection(related='statement_line_id.line_type')
    style = fields.Char()
    indent = fields.Integer()
    note_numbers = fields.Char(string="Nota")
    visible = fields.Boolean(string="Visible", default=True)
    amount_1 = fields.Float(string="Valor período 1")
    amount_2 = fields.Float(string="Valor período 2")
    amount_3 = fields.Float(string="Valor período 3")
    display_1 = fields.Float(string="Período 1", digits=(16, 0))
    display_2 = fields.Float(string="Período 2", digits=(16, 0))
    display_3 = fields.Float(string="Período 3", digits=(16, 0))
    variation = fields.Float(string="Variación $", digits=(16, 0))
    variation_pct = fields.Float(string="Variación %", digits=(16, 1))

    def write(self, vals):
        if not self.env.context.get('odone_fs_engine'):
            self.report_id._check_not_approved()
        return super().write(vals)

    def action_open_detail(self):
        """Accounts behind the line (drill-down)."""
        self.ensure_one()
        line = self.statement_line_id
        domain = [('report_id', '=', self.report_id.id)]
        if line.line_type == 'classification':
            domain.append(('classification_id', 'in', line.classification_ids.ids))
        elif line.line_type == 'prefix':
            include, exclude = parse_prefixes(line.prefixes)
            codes = [b.account_code for b in self.report_id.balance_ids if match_prefixes(b.account_code, include, exclude)]
            domain.append(('account_code', 'in', codes))
        elif line.line_type == 'result':
            domain.append(('classification_id.section', 'in', list(RESULT_SECTIONS)))
        else:
            raise UserError(_("La línea %(line)s es una fórmula: %(formula)s", line=self.name,
                              formula=line.formula or ''))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Cuentas de %s", self.name),
            'res_model': 'odone.fs.report.balance',
            'view_mode': 'list',
            'domain': domain,
            'context': {'report_period_labels': self.report_id.period_labels},
        }


class OdoneFsReportNote(models.Model):
    _name = 'odone.fs.report.note'
    _description = "Nota calculada de un juego de EEFF"
    _order = 'report_id, display_number, id'

    report_id = fields.Many2one('odone.fs.report', required=True, ondelete='cascade', index=True)
    note_id = fields.Many2one('odone.fs.note', string="Nota del formato", required=True, ondelete='cascade')
    display_number = fields.Integer(string="Número")
    title = fields.Char(string="Título")
    note_type = fields.Selection([('figures', "Con cifras"), ('narrative', "Narrativa")], string="Tipo")
    visible = fields.Boolean(string="Visible")
    referenced_in = fields.Char(string="Se referencia en")
    amount_1 = fields.Float(string="Total período 1")
    amount_2 = fields.Float(string="Total período 2")
    amount_3 = fields.Float(string="Total período 3")
    display_1 = fields.Float(string="Período 1", digits=(16, 0))
    display_2 = fields.Float(string="Período 2", digits=(16, 0))
    display_3 = fields.Float(string="Período 3", digits=(16, 0))
    variation = fields.Float(string="Variación $", digits=(16, 0))
    variation_pct = fields.Float(string="Variación %", digits=(16, 1))
    detail_ids = fields.One2many('odone.fs.report.note.detail', 'report_note_id', string="Detalle")
    base_text = fields.Html(string="Texto base calculado", readonly=True)
    text = fields.Html(string="Texto")
    text_source = fields.Selection([
        ('base', "Texto base"),
        ('ai', "Redactado con IA"),
        ('manual', "Editado a mano"),
    ], string="Origen del texto", default='base')
    locked = fields.Boolean(string="Texto bloqueado",
                            help="No cambia al recalcular ni al redactar con IA. Se activa al editar el texto a mano.")
    signature = fields.Char()
    ai_signature = fields.Char()
    ai_outdated = fields.Boolean(string="Cifras cambiaron después de la IA")
    ai_model = fields.Char(string="Modelo IA")

    @api.depends('display_number', 'title')
    def _compute_display_name(self):
        for note in self:
            note.display_name = _("Nota %(number)s. %(title)s", number=note.display_number, title=note.title or '')

    def write(self, vals):
        if not self.env.context.get('odone_fs_engine'):
            self.report_id._check_not_approved()
            if 'text' in vals and not self.env.context.get('odone_fs_ai'):
                vals = dict(vals, locked=True, text_source='manual')
        return super().write(vals)

    def action_unlock(self):
        for note in self:
            note.with_context(odone_fs_engine=True).write({
                'locked': False, 'text': note.base_text, 'text_source': 'base', 'ai_outdated': False})

    def action_lock(self):
        self.with_context(odone_fs_engine=True).write({'locked': True})

    def action_ai_write(self):
        return self._ai_write()

    def action_ai_preview(self):
        self.ensure_one()
        system_prompt, user_prompt = self._ai_prompts()
        wizard = self.env['odone.fs.ai.preview'].create({
            'report_note_id': self.id, 'system_prompt': system_prompt, 'user_prompt': user_prompt})
        return {
            'type': 'ir.actions.act_window',
            'name': _("Prompt que se envía a la IA"),
            'res_model': 'odone.fs.ai.preview',
            'res_id': wizard.id,
            'view_mode': 'form',
            'target': 'new',
        }


class OdoneFsReportNoteDetail(models.Model):
    _name = 'odone.fs.report.note.detail'
    _description = "Detalle de una nota calculada"
    _order = 'report_note_id, sequence, id'

    report_note_id = fields.Many2one('odone.fs.report.note', required=True, ondelete='cascade', index=True)
    sequence = fields.Integer()
    name = fields.Char(string="Detalle")
    amount_1 = fields.Float(string="Valor período 1")
    amount_2 = fields.Float(string="Valor período 2")
    amount_3 = fields.Float(string="Valor período 3")
    display_1 = fields.Float(string="Período 1", digits=(16, 0))
    display_2 = fields.Float(string="Período 2", digits=(16, 0))
    display_3 = fields.Float(string="Período 3", digits=(16, 0))
    variation = fields.Float(string="Variación $", digits=(16, 0))
    variation_pct = fields.Float(string="Variación %", digits=(16, 1))


class OdoneFsReportIssue(models.Model):
    _name = 'odone.fs.report.issue'
    _description = "Resultado de validación de un juego de EEFF"
    _order = 'report_id, severity_order, id'

    report_id = fields.Many2one('odone.fs.report', required=True, ondelete='cascade', index=True)
    severity = fields.Selection([
        ('error', "Error"),
        ('warning', "Advertencia"),
        ('ok', "OK"),
    ], string="Severidad", required=True)
    severity_order = fields.Integer(compute='_compute_severity_order', store=True)
    category = fields.Selection([
        ('unmapped', "Homologación"),
        ('formula', "Fórmula"),
        ('check', "Cuadre"),
        ('note', "Notas"),
        ('lock', "Cierre contable"),
        ('source', "Fuente de saldos"),
    ], string="Tipo")
    name = fields.Char(string="Mensaje", required=True)
    period_label = fields.Char(string="Período")
    account_code = fields.Char(string="Cuenta")
    account_name = fields.Char(string="Nombre de la cuenta")
    amount = fields.Float(string="Valor / diferencia")
    check_id = fields.Many2one('odone.fs.check', string="Validación", ondelete='set null')
    left_value = fields.Float(string="Izquierda")
    right_value = fields.Float(string="Derecha")

    @api.depends('severity')
    def _compute_severity_order(self):
        order = {'error': 1, 'warning': 2, 'ok': 3}
        for issue in self:
            issue.severity_order = order.get(issue.severity, 9)


class OdoneFsReportBalance(models.Model):
    _name = 'odone.fs.report.balance'
    _description = "Balance homologado de un juego de EEFF"
    _order = 'report_id, account_code'

    report_id = fields.Many2one('odone.fs.report', required=True, ondelete='cascade', index=True)
    account_code = fields.Char(string="Cuenta")
    account_name = fields.Char(string="Nombre")
    account_id = fields.Many2one('account.account', string="Cuenta contable")
    mapping_id = fields.Many2one('odone.fs.mapping', string="Prefijo homologado", ondelete='set null')
    classification_id = fields.Many2one('odone.fs.classification', string="Clasificación", ondelete='set null')
    section = fields.Selection(related='classification_id.section', string="Sección")
    note_id = fields.Many2one('odone.fs.note', string="Nota", ondelete='set null')
    detail = fields.Char(string="Detalle")
    balance_1 = fields.Float(string="Saldo período 1")
    balance_2 = fields.Float(string="Saldo período 2")
    balance_3 = fields.Float(string="Saldo período 3")
    natural_1 = fields.Float(string="Natural período 1")
    natural_2 = fields.Float(string="Natural período 2")
    natural_3 = fields.Float(string="Natural período 3")

    def action_open_move_lines(self):
        self.ensure_one()
        if not self.account_id:
            raise UserError(_("La cuenta %s viene de un balance cargado: no tiene apuntes en Odoo.", self.account_code))
        report = self.report_id
        period = report._get_periods()[:1]
        domain = [('account_id', '=', self.account_id.id), ('company_id', '=', report.company_id.id),
                  ('parent_state', '=', 'posted'), ('date', '<=', period.date_to)]
        if self.account_id.account_type in PL_ACCOUNT_TYPES:
            domain.append(('date', '>=', period.date_from))
        if report.excluded_journal_ids:
            domain.append(('journal_id', 'not in', report.excluded_journal_ids.ids))
        return {
            'type': 'ir.actions.act_window',
            'name': _("Apuntes de %s", self.account_code),
            'res_model': 'account.move.line',
            'view_mode': 'list,form',
            'domain': domain,
        }


class OdoneFsReportEquity(models.Model):
    _name = 'odone.fs.report.equity'
    _description = "Celda del estado de cambios en el patrimonio"
    _order = 'report_id, period_index, id'

    report_id = fields.Many2one('odone.fs.report', required=True, ondelete='cascade', index=True)
    statement_id = fields.Many2one('odone.fs.statement', ondelete='cascade')
    period_index = fields.Integer()
    period_label = fields.Char(string="Período")
    row_type = fields.Selection(EQUITY_ROWS, string="Fila")
    statement_line_id = fields.Many2one('odone.fs.statement.line', string="Columna", ondelete='cascade')
    column_label = fields.Char(string="Componente")
    column_sequence = fields.Integer()
    amount = fields.Float(string="Valor")
    display = fields.Float(string="Valor presentado", digits=(16, 0))
