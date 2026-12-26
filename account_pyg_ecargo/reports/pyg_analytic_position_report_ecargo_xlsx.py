# -*- coding: utf-8 -*-

from odoo import models


class ReportPygAnalyticPositionReportEcargo(models.AbstractModel):
    _name = 'report.account_pyg_ecargo.pyg_analytic_position_report_ecargo'
    _inherit = 'report.report_xlsx.abstract'
    _description = 'Commissions Report (Purchase Orders) XLSX'

    def generate_xlsx_report(self, workbook, data, objs):
        _ = self.env._
        bold = workbook.add_format({'bold': True, 'valign': 'vcenter'})
        money = workbook.add_format({
            'num_format': '_-[$$-es-CO] * #,##0.00_-;-[$$-es-CO] * #,##0.00_-',
            'valign': 'vcenter',
        })
        cell = workbook.add_format({'valign': 'vcenter'})
        large_text = workbook.add_format({'valign': 'vcenter', 'text_wrap': True})
        money_total = workbook.add_format({
            'bold': True,
            'valign': 'vcenter',
            'num_format': '_-[$$-es-CO] * #,##0.00_-;-[$$-es-CO] * #,##0.00_-',
        })
        commitment_row = workbook.add_format({'valign': 'vcenter', 'italic': True, 'font_color': '#8A5A00'})
        commitment_money = workbook.add_format({
            'valign': 'vcenter',
            'italic': True,
            'font_color': '#8A5A00',
            'num_format': '_-[$$-es-CO] * #,##0.00_-;-[$$-es-CO] * #,##0.00_-',
        })

        accounts = data.get('account_ids')
        for account in accounts:
            worksheet = workbook.add_worksheet(account.get('name'))
            worksheet.set_column('A:B', 15, cell)
            worksheet.set_column('C:C', 10, cell)
            worksheet.set_column('D:D', 30, large_text)
            worksheet.set_column('E:I', 18, cell)
            worksheet.set_column('J:J', 5, cell)
            worksheet.set_column('K:K', 10, cell)
            worksheet.set_column('L:L', 60, large_text)
            worksheet.set_column('M:O', 30, large_text)
            worksheet.set_column('P:P', 10, cell)
            worksheet.set_column('Q:Q', 50, large_text)
            worksheet.set_column('R:T', 15, cell)
            worksheet.set_column('U:U', 30, large_text)
            worksheet.set_column('V:V', 18, cell)
            worksheet.set_column('W:W', 18, cell)
            worksheet.set_column('X:X', 18, cell)
            worksheet.set_column('Y:Y', 18, cell)
            worksheet.set_column('Z:Z', 12, cell)

            currency_id = self.env.company.currency_id
            account_name = '%s - %s' % (account.get('name'), currency_id.name)
            name_a1 = _('Summary for position: %s', account_name)
            worksheet.merge_range('A1:I1', name_a1, bold)

            total_executed = account.get('total_executed', 0.0)
            total_commitment = account.get('total_commitment', 0.0)
            worksheet.write('A3', _('Accounting Expense'), bold)
            worksheet.write('B3', total_executed, money)
            worksheet.write('A4', _('Pending Commitment (PO)'), bold)
            worksheet.write('B4', total_commitment, money)
            worksheet.write('A5', _('Projected Expense'), bold)
            worksheet.write('B5', total_executed + total_commitment, money_total)

            worksheet.write('A7', _('Type'), bold)
            worksheet.write('B7', _('Document'), bold)
            worksheet.write('C7', _('Date'), bold)
            worksheet.write('D7', _('Partner'), bold)
            worksheet.write('E7', _('Income'), bold)
            worksheet.write('F7', _('Expense'), bold)
            worksheet.write('G7', _('Profitability'), bold)
            worksheet.write('H7', _('Profitability (USD)'), bold)
            worksheet.write('I7', _('Profitability (Doc)'), bold)
            worksheet.write('J7', _('Currency'), bold)
            worksheet.write('K7', _('Rate'), bold)
            worksheet.write('L7', _('Detail'), bold)
            worksheet.write('M7', _('Origin'), bold)
            worksheet.write('N7', _('Destination'), bold)
            worksheet.write('O7', _('Vessel'), bold)
            worksheet.write('P7', _('Weight'), bold)
            worksheet.write('Q7', _('Position'), bold)
            worksheet.write('R7', _('HBL'), bold)
            worksheet.write('S7', _('Volume'), bold)
            worksheet.write('T7', _('ETA'), bold)
            worksheet.write('U7', _('Salesperson'), bold)
            worksheet.write('V7', _('Analytic Account Status'), bold)
            worksheet.write('W7', _('Service Level'), bold)
            worksheet.write('X7', _('Consol ID'), bold)
            worksheet.write('Y7', _('Release Status'), bold)
            worksheet.write('Z7', _('Due Days'), bold)

            row = 8
            sum_profit = 0.0
            sum_loss = 0.0
            sum_profitability = 0.0
            sum_profitability_usd = 0.0
            sum_profitability_doc = 0.0
            for line in account.get('line_ids'):
                fmt_text = commitment_row if line.get('is_commitment') else cell
                fmt_money = commitment_money if line.get('is_commitment') else money
                sum_profit += line.get('profit') or 0.0
                sum_loss += line.get('loss') or 0.0
                sum_profitability += line.get('profitability') or 0.0
                sum_profitability_usd += line.get('profitability_usd') or 0.0
                sum_profitability_doc += line.get('profitability_doc') or 0.0
                worksheet.write('A%s' % row, line.get('type_doc'), fmt_text)
                worksheet.write('B%s' % row, line.get('move'), fmt_text)
                worksheet.write('C%s' % row, line.get('date'), fmt_text)
                worksheet.write('D%s' % row, line.get('partner'), fmt_text)
                worksheet.write('E%s' % row, line.get('profit'), fmt_money)
                worksheet.write('F%s' % row, line.get('loss'), fmt_money)
                worksheet.write('G%s' % row, line.get('profitability'), fmt_money)
                worksheet.write('H%s' % row, line.get('profitability_usd'), fmt_money)
                worksheet.write('I%s' % row, line.get('profitability_doc'), fmt_money)
                worksheet.write('J%s' % row, line.get('currency'), fmt_text)
                worksheet.write('K%s' % row, line.get('rate'), fmt_text)
                worksheet.write('L%s' % row, line.get('detail'), fmt_text)
                worksheet.write('M%s' % row, line.get('origin'), fmt_text)
                worksheet.write('N%s' % row, line.get('destination'), fmt_text)
                worksheet.write('O%s' % row, line.get('motor'), fmt_text)
                worksheet.write('P%s' % row, line.get('weight'), fmt_text)
                worksheet.write('Q%s' % row, line.get('position'), fmt_text)
                worksheet.write('R%s' % row, line.get('hbl'), fmt_text)
                worksheet.write('S%s' % row, line.get('volume'), fmt_text)
                worksheet.write('T%s' % row, line.get('eta'), fmt_text)
                worksheet.write('U%s' % row, line.get('salesman'), fmt_text)
                worksheet.write('V%s' % row, line.get('analytic_state'), fmt_text)
                worksheet.write('W%s' % row, line.get('service_level'), fmt_text)
                worksheet.write('X%s' % row, line.get('id_consol'), fmt_text)
                worksheet.write('Y%s' % row, line.get('release_status'), fmt_text)
                worksheet.write('Z%s' % row, line.get('due_days'), fmt_text)
                row += 1

            worksheet.write('D%s' % row, _('Total'), bold)
            worksheet.write('E%s' % row, sum_profit, money_total)
            worksheet.write('F%s' % row, sum_loss, money_total)
            worksheet.write('G%s' % row, sum_profitability, money_total)
            worksheet.write('H%s' % row, sum_profitability_usd, money_total)
            worksheet.write('I%s' % row, sum_profitability_doc, money_total)
