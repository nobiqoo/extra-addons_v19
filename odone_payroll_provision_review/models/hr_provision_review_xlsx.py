# -*- coding: utf-8 -*-
"""Excel work paper of the provision review (8 sheets, live formulas)."""
import base64
import io

import xlsxwriter

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

LARGE_REVIEW_LINES = 3000


class HrProvisionReview(models.Model):
    _inherit = 'hr.provision.review'

    def action_export_xlsx(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("Calcule la revisión antes de exportarla."))
        if len(self.line_ids) > LARGE_REVIEW_LINES and not self.env.context.get('provision_xlsx_now'):
            self.env.ref('odone_payroll_provision_review.ir_cron_provision_review_xlsx')._trigger()
            self.with_context(provision_unlock=True).write({'excel_attachment_id': False})
            self.message_post(body=_("Excel en preparación en segundo plano; quedará adjunto a la revisión."))
            return True
        attachment = self._generate_xlsx()
        return {'type': 'ir.actions.act_url', 'url': f'/web/content/{attachment.id}?download=true', 'target': 'self'}

    def _cron_generate_xlsx(self):
        reviews = self.search([('excel_attachment_id', '=', False), ('state', 'in', ('computed', 'in_review', 'approved'))])
        for review in reviews.filtered(lambda r: len(r.line_ids) > LARGE_REVIEW_LINES):
            review._generate_xlsx()
            review._notify_user(review.computed_by or self.env.user, _('Excel listo'),
                                _('El Excel de %s quedó adjunto a la revisión.', review.name))
            self.env.cr.commit()

    def _generate_xlsx(self):
        self.ensure_one()
        output = io.BytesIO()
        workbook = xlsxwriter.Workbook(output, {'in_memory': True, 'strings_to_numbers': False})
        styles = self._xlsx_styles(workbook)
        detail_rows = self._xlsx_detail(workbook, styles)
        self._xlsx_summary(workbook, styles, detail_rows)
        self._xlsx_trace(workbook, styles)
        self._xlsx_movements(workbook, styles)
        self._xlsx_accounting(workbook, styles)
        self._xlsx_issues(workbook, styles)
        self._xlsx_ai(workbook, styles)
        self._xlsx_parameters(workbook, styles)
        # The summary is the first sheet the reviewer sees
        workbook.worksheets_objs.insert(0, workbook.worksheets_objs.pop(1))
        workbook.worksheets_objs[0].activate()
        workbook.close()
        name = f"{self.name.replace('/', '-')}_provisiones_{self.date_to}.xlsx"
        attachment = self.env['ir.attachment'].create({
            'name': name,
            'datas': base64.b64encode(output.getvalue()),
            'res_model': self._name,
            'res_id': self.id,
            'mimetype': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        })
        self.with_context(provision_unlock=True).write({'excel_attachment_id': attachment.id})
        return attachment

    def _xlsx_styles(self, workbook):
        money = '#,##0.00;[Red]-#,##0.00'
        return {
            'title': workbook.add_format({'bold': True, 'font_size': 14}),
            'header': workbook.add_format({'bold': True, 'bg_color': '#1F4E78', 'font_color': '#FFFFFF',
                                           'text_wrap': True, 'valign': 'vcenter', 'border': 1}),
            'money': workbook.add_format({'num_format': money}),
            'money_bold': workbook.add_format({'num_format': money, 'bold': True, 'top': 1}),
            'date': workbook.add_format({'num_format': 'yyyy-mm-dd'}),
            'text': workbook.add_format({'text_wrap': False}),
            'wrap': workbook.add_format({'text_wrap': True, 'valign': 'top'}),
            'bold': workbook.add_format({'bold': True}),
            'red': workbook.add_format({'bg_color': '#F8CBAD'}),
            'yellow': workbook.add_format({'bg_color': '#FFE699'}),
            'green': workbook.add_format({'bg_color': '#C6EFCE'}),
            'number': workbook.add_format({'num_format': '#,##0.00'}),
        }

    def _xlsx_table(self, sheet, styles, headers, rows, widths=None, row_start=0, formats=None):
        for col, header in enumerate(headers):
            sheet.write(row_start, col, header, styles['header'])
            if widths:
                sheet.set_column(col, col, widths[col] if col < len(widths) else 14)
        sheet.set_row(row_start, 32)
        for r, row in enumerate(rows, start=row_start + 1):
            for c, value in enumerate(row):
                fmt = formats[c] if formats and c < len(formats) else None
                if isinstance(value, str) and value.startswith('='):
                    sheet.write_formula(r, c, value, styles[fmt] if fmt else None)
                elif fmt == 'date' and value:
                    sheet.write_datetime(r, c, fields.Datetime.to_datetime(value), styles['date'])
                elif value is False or value is None:
                    sheet.write_blank(r, c, None)
                else:
                    sheet.write(r, c, value, styles[fmt] if fmt else None)
        last = row_start + len(rows)
        sheet.autofilter(row_start, 0, max(last, row_start), len(headers) - 1)
        sheet.freeze_panes(row_start + 1, 2)
        return last

    def _xlsx_detail(self, workbook, styles):
        sheet = workbook.add_worksheet(_('Detalle'))
        headers = [_('Línea'), _('Empleado'), _('Identificación'), _('Departamento'), _('Cuenta analítica'),
                   _('Concepto'), _('Modelo'), _('Tipo de contrato'), _('Tipo de salario'), _('Ingreso'), _('Retiro'),
                   _('Salario'), _('Base'), _('Días'), _('Días no remunerados'), _('Saldo inicial'), _('Provisión'),
                   _('Pagos y consumos'), _('Ajustes'), _('Saldo final'), _('Obligación recalculada'),
                   _('Diferencia'), _('Cuenta'), _('Saldo contable'), _('Diferencia contable'), _('Semáforo'),
                   _('Informativa')]
        rows = []
        lines = self.line_ids.sorted(lambda l: (l.employee_id.name or '', l.concept_id.sequence))
        for index, line in enumerate(lines, start=2):
            employee = line.employee_id
            rows.append([
                line.id, employee.name, employee.identification_id if 'identification_id' in employee._fields else '',
                line.department_id.name or '', line.analytic_account_id.name or '', line.concept_id.name,
                dict(line._fields['provision_model'].selection).get(line.provision_model, ''),
                line.contract_type_id.display_name or '', line.wage_type or '', line.date_start, line.settlement_date,
                line.wage, line.base_amount, line.days_worked, line.days_unpaid, line.opening_balance,
                line.period_provision, line.payments, line.adjustments,
                f'=P{index}+Q{index}-R{index}+S{index}',
                line.recomputed_obligation,
                f'=IF(AA{index}="sí",0,U{index}-T{index})',
                line.account_id.code or '',
                line.accounting_balance if line.accounting_group_leader else 0.0,
                line.diff_accounting if line.accounting_group_leader else 0.0,
                dict(line._fields['status'].selection).get(line.status, ''),
                'sí' if line.informative else 'no',
            ])
        money = ['money'] * 30
        formats = [None, None, None, None, None, None, None, None, None, 'date', 'date', 'money', 'money', 'number',
                   'number'] + money[:10] + [None, None]
        widths = [7, 32, 14, 18, 18, 22, 14, 16, 12, 11, 11] + [15] * 16
        last = self._xlsx_table(sheet, styles, headers, rows, widths, formats=formats)
        if rows:
            total_row = last + 1
            sheet.write(total_row, 1, _('Total'), styles['bold'])
            for col in range(15, 25):
                if col == 22:
                    continue
                letter = xlsxwriter.utility.xl_col_to_name(col)
                sheet.write_formula(total_row, col, f'=SUBTOTAL(9,{letter}2:{letter}{last + 1})', styles['money_bold'])
            sheet.conditional_format(1, 25, last, 25, {'type': 'cell', 'criteria': '==', 'value': '"Error"',
                                                         'format': styles['red']})
            sheet.conditional_format(1, 25, last, 25, {'type': 'cell', 'criteria': '==', 'value': '"Advertencia"',
                                                         'format': styles['yellow']})
            sheet.conditional_format(1, 25, last, 25, {'type': 'cell', 'criteria': '==', 'value': '"OK"',
                                                         'format': styles['green']})
            tolerance = self.tolerance_amount or 0.0
            for col in (21, 24):
                sheet.conditional_format(1, col, last, col, {'type': 'cell', 'criteria': 'not between',
                                                             'minimum': -tolerance, 'maximum': tolerance,
                                                             'format': styles['red']})
        return len(rows)

    def _xlsx_summary(self, workbook, styles, detail_rows):
        sheet = workbook.add_worksheet(_('Resumen'))
        sheet.write(0, 0, _('Revisión de provisiones %s', self.name), styles['title'])
        info = [
            (_('Compañía'), self.company_id.name),
            (_('Periodo'), f'{self.date_from} – {self.date_to}'),
            (_('Modelo de provisión'), dict(self._fields['provision_model'].selection).get(self.provision_model, '')),
            (_('Estado'), dict(self._fields['state'].selection).get(self.state)),
            (_('Aprobada por'), self.approved_by.name or ''),
            (_('Fecha de aprobación'), fields.Datetime.to_string(self.approved_date) if self.approved_date else ''),
            (_('Calculada'), fields.Datetime.to_string(self.computed_date) if self.computed_date else ''),
        ]
        for row, (label, value) in enumerate(info, start=2):
            sheet.write(row, 0, label, styles['bold'])
            sheet.write(row, 1, value)
        headers = [_('Concepto'), _('Líneas'), _('Saldo inicial'), _('Provisión'), _('Pagos y consumos'), _('Ajustes'),
                   _('Saldo final'), _('Obligación recalculada'), _('Diferencia'), _('Saldo contable'),
                   _('Diferencia contable'), _('Errores abiertos'), _('Advertencias abiertas')]
        start = len(info) + 3
        end = detail_rows + 1
        rows = []
        detail = "'%s'" % _('Detalle')
        for total in self._concept_totals():
            criteria = f'{detail}!$F$2:$F${end},"{total["concept"]}"'
            row = [total['concept'], f'=COUNTIF({detail}!$F$2:$F${end},"{total["concept"]}")']
            for col in ('P', 'Q', 'R', 'S', 'T', 'U', 'V', 'X', 'Y'):
                row.append(f'=SUMIFS({detail}!${col}$2:${col}${end},{criteria})')
            row += [total['errors'], total['warnings']]
            rows.append(row)
        formats = [None, None] + ['money'] * 9 + [None, None]
        widths = [28, 8] + [17] * 11
        last = self._xlsx_table(sheet, styles, headers, rows, widths, row_start=start, formats=formats)
        sheet.write(last + 1, 0, _('Total'), styles['bold'])
        for col in range(2, 11):
            letter = xlsxwriter.utility.xl_col_to_name(col)
            sheet.write_formula(last + 1, col, f'=SUM({letter}{start + 2}:{letter}{last + 1})', styles['money_bold'])
        sheet.write(last + 3, 0, _('Inconsistencias abiertas por severidad'), styles['bold'])
        sheet.write(last + 4, 0, _('Errores'))
        sheet.write(last + 4, 1, self.issue_error_count)
        sheet.write(last + 5, 0, _('Advertencias'))
        sheet.write(last + 5, 1, self.issue_warning_count)
        sheet.write(last + 6, 0, _('Informativas'))
        sheet.write(last + 6, 1, self.issue_info_count)
        sheet.write(last + 8, 0, _('Los totales son fórmulas sobre la hoja Detalle; ningún valor se calcula fuera de Odoo.'))

    def _xlsx_trace(self, workbook, styles):
        sheet = workbook.add_worksheet(_('Traza'))
        headers = [_('Línea'), _('Empleado'), _('Concepto'), _('Paso'), _('Tipo'), _('Descripción'), _('Fórmula'),
                   _('Resultado'), _('Documento fuente'), _('Norma')]
        rows = []
        steps = dict(self.env['hr.provision.review.trace']._fields['step_code'].selection)
        for trace in self.env['hr.provision.review.trace'].search([('review_id', '=', self.id)]):
            line = trace.line_id
            rows.append([line.id, line.employee_id.name, line.concept_id.name, trace.sequence,
                         steps.get(trace.step_code, ''), trace.label, trace.formula, trace.result,
                         trace.source_label or trace.source_model or '', trace.legal_ref or ''])
        self._xlsx_table(sheet, styles, headers, rows, [7, 30, 20, 6, 14, 34, 70, 16, 30, 22],
                         formats=[None] * 7 + ['money'])

    def _xlsx_movements(self, workbook, styles):
        sheet = workbook.add_worksheet(_('Movimientos'))
        headers = [_('Línea'), _('Empleado'), _('Concepto'), _('Fecha'), _('Periodo'), _('Tipo'), _('Código'),
                   _('Nómina'), _('Valor')]
        kinds = dict(self.env['hr.provision.review.move']._fields['kind'].selection)
        rows = [[m.line_id.id, m.employee_id.name, m.concept_id.name, m.date, m.period_name or '',
                 kinds.get(m.kind, ''), m.code or '', m.payslip_id.display_name or '', m.amount]
                for m in self.move_ids]
        self._xlsx_table(sheet, styles, headers, rows, [7, 30, 20, 11, 18, 12, 14, 26, 16],
                         formats=[None, None, None, 'date', None, None, None, None, 'money'])

    def _xlsx_accounting(self, workbook, styles):
        sheet = workbook.add_worksheet(_('Conciliación contable'))
        headers = [_('Cuenta'), _('Tercero'), _('Conceptos'), _('Saldo contable del ciclo'),
                   _('Provisionado en el ciclo'), _('Diferencia'), _('Saldo contable total'),
                   _('Saldo de periodos anteriores')]
        groups = {}
        for line in self.line_ids.filtered(lambda l: l.account_id and not l.informative):
            key = (line.account_id, line.partner_id)
            groups.setdefault(key, self.env['hr.provision.review.line'])
            groups[key] |= line
        rows = []
        for index, ((account, partner), lines) in enumerate(sorted(groups.items(), key=lambda g: (
                g[0][0].code or '', g[0][1].name or '')), start=2):
            leader = lines[0]
            rows.append([account.display_name, partner.display_name, ', '.join(lines.concept_id.mapped('name')),
                         leader.accounting_balance, leader.accounting_balance - leader.diff_accounting,
                         f'=D{index}-E{index}', leader.accounting_total, leader.accounting_prior_balance])
        last = self._xlsx_table(sheet, styles, headers, rows, [34, 34, 30, 17, 17, 17, 17, 17],
                                formats=[None, None, None, 'money', 'money', 'money', 'money', 'money'])
        if rows:
            tolerance = self.tolerance_amount or 0.0
            sheet.conditional_format(1, 5, last, 5, {'type': 'cell', 'criteria': 'not between', 'minimum': -tolerance,
                                                     'maximum': tolerance, 'format': styles['red']})

    def _xlsx_issues(self, workbook, styles):
        sheet = workbook.add_worksheet(_('Inconsistencias'))
        headers = [_('Regla'), _('Severidad'), _('Origen'), _('Empleado'), _('Concepto'), _('Mensaje'),
                   _('Esperado'), _('Real'), _('Diferencia'), _('Norma'), _('Estado'), _('Justificación'),
                   _('Resuelta por'), _('Fecha')]
        Issue = self.env['hr.provision.review.issue']
        severity = dict(Issue._fields['severity'].selection)
        state = dict(Issue._fields['state'].selection)
        origin = dict(Issue._fields['origin'].selection)
        rows = [[i.rule_code or '', severity.get(i.severity), origin.get(i.origin), i.employee_id.name or '',
                 i.concept_id.name or '', i.message, i.expected_value, i.actual_value, i.difference,
                 i.legal_ref or '', state.get(i.state), i.justification or '', i.user_id.name or '',
                 fields.Datetime.to_string(i.resolution_date) if i.resolution_date else '']
                for i in self.issue_ids]
        last = self._xlsx_table(sheet, styles, headers, rows, [10, 12, 9, 30, 20, 60, 15, 15, 15, 22, 12, 40, 20, 18],
                                formats=[None] * 6 + ['money'] * 3)
        if rows:
            sheet.conditional_format(1, 1, last, 1, {'type': 'cell', 'criteria': '==', 'value': '"Error"',
                                                     'format': styles['red']})
            sheet.conditional_format(1, 1, last, 1, {'type': 'cell', 'criteria': '==', 'value': '"Advertencia"',
                                                     'format': styles['yellow']})

    def _xlsx_ai(self, workbook, styles):
        sheet = workbook.add_worksheet(_('Análisis IA'))
        sheet.set_column(0, 0, 22)
        sheet.set_column(1, 1, 110)
        info = [
            (_('Modelo'), self.ai_analysis_model or ''),
            (_('Fecha'), fields.Datetime.to_string(self.ai_analysis_date) if self.ai_analysis_date else ''),
            (_('Pedido por'), self.ai_analysis_user_id.name or ''),
            (_('Análisis'), html2plaintext(self.ai_summary or '') or _('Sin análisis IA.')),
        ]
        for row, (label, value) in enumerate(info):
            sheet.write(row, 0, label, styles['bold'])
            sheet.write(row, 1, value, styles['wrap'])
        headers = [_('Severidad'), _('Hallazgo'), _('Empleado'), _('Concepto'), _('Acción sugerida'), _('Norma'),
                   _('Lección'), _('Estado')]
        ai_issues = self.issue_ids.filtered(lambda i: i.origin == 'ai')
        rows = [[i.severity, i.message, i.employee_id.name or '', i.concept_id.name or '', i.suggested_action or '',
                 i.legal_ref or '', i.lesson_id.name or '', i.state] for i in ai_issues]
        self._xlsx_table(sheet, styles, headers, rows, [12, 110, 30, 20, 50, 22, 30, 12], row_start=len(info) + 2)

    def _xlsx_parameters(self, workbook, styles):
        sheet = workbook.add_worksheet(_('Parámetros'))
        sheet.set_column(0, 0, 40)
        sheet.set_column(1, 4, 22)
        params = self.env['ir.config_parameter'].sudo()
        smmlv = self._get_smmlv()
        try:
            transport = self.env['economic.variable'].sudo().with_company(self.company_id).get_value_by_date(
                'SUB_TRANS', self.date_to)
        except Exception:  # noqa: BLE001 - missing yearly value
            transport = 0.0
        rows = [
            (_('SMMLV'), smmlv),
            (_('Auxilio de transporte'), transport),
            (_('Tolerancia ($)'), self.tolerance_amount),
            (_('Tolerancia (%)'), self.tolerance_pct),
            (_('Modelo de provisión'), dict(self._fields['provision_model'].selection).get(self.provision_model, '')),
            (_('% cesantías (modelo porcentaje)'), params.get_param('hr_payroll_co.severance_percentage') or ''),
            (_('% intereses (modelo porcentaje)'), params.get_param('hr_payroll_co.interest_severance_percentage') or ''),
            (_('% prima (modelo porcentaje)'), params.get_param('hr_payroll_co.prima_percentage') or ''),
            (_('% vacaciones (modelo porcentaje)'), params.get_param('hr_payroll_co.holidays_percentage') or ''),
            (_('Revisión anterior'), self.previous_review_id.name or _('Ninguna: saldos desde la historia')),
        ]
        sheet.write(0, 0, _('Parámetro'), styles['header'])
        sheet.write(0, 1, _('Valor'), styles['header'])
        for row, (label, value) in enumerate(rows, start=1):
            sheet.write(row, 0, label)
            sheet.write(row, 1, value, styles['money'] if isinstance(value, float) else None)
        start = len(rows) + 3
        headers = [_('Concepto'), _('Concepto de provisión'), _('Liquidación'), _('Fórmula'), _('Norma')]
        concept_rows = [[c.name, c.provision_code or '', c.settlement_codes or '', c.formula or '', c.legal_ref or '']
                        for c in self.concept_ids]
        for col, header in enumerate(headers):
            sheet.write(start, col, header, styles['header'])
        for r, row in enumerate(concept_rows, start=start + 1):
            for c, value in enumerate(row):
                sheet.write(r, c, value)
        rules_start = start + len(concept_rows) + 3
        sheet.write(rules_start, 0, _('Reglas activas'), styles['bold'])
        for r, rule in enumerate(self.env['hr.provision.rule']._get_rules_for_company(self.company_id),
                                 start=rules_start + 1):
            sheet.write(r, 0, f'{rule.code} {rule.name}')
            sheet.write(r, 1, dict(rule._fields['severity'].selection).get(rule.severity))
            sheet.write(r, 2, rule.threshold)
            sheet.write(r, 3, rule.legal_ref or '')
