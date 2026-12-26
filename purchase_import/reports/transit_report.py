# -*- coding: utf-8 -*-

from odoo import models

COLUMNS = (
    ("line_type", "Tipo", "selection"),
    ("import_id", "Importación", "many2one"),
    ("purchase_id", "OC", "many2one"),
    ("partner_id", "Proveedor", "many2one"),
    ("invoice_id", "Factura", "many2one"),
    ("product_id", "Producto", "many2one"),
    ("account_id", "Cuenta", "many2one"),
    ("policy", "Política", "selection"),
    ("quantity", "Cant. reconocida", "flotante"),
    ("amount", "Valor reconocido", "monetario"),
    ("qty_released", "Cant. liberada", "flotante"),
    ("amount_released", "Valor liberado", "monetario"),
    ("qty_pending", "Cant. pendiente", "flotante"),
    ("amount_pending", "Saldo al corte", "monetario"),
)


class ReportPurchaseImportTransit(models.AbstractModel):
    _name = "report.purchase_import.report_transit_xlsx"
    _inherit = "report.report_xlsx.abstract"
    _description = "Informe de mercancía en tránsito (Excel)"

    def generate_xlsx_report(self, workbook, data, wizards):
        bold = workbook.add_format({"bold": True})
        monetario = workbook.add_format({"num_format": "$#,##0"})
        monetario_bold = workbook.add_format({"num_format": "$#,##0", "bold": True})
        for wizard in wizards:
            sheet = workbook.add_worksheet("Tránsito %s" % wizard.date)
            sheet.write(0, 0, "Mercancía en tránsito al %s - %s" % (wizard.date, wizard.company_id.name), bold)
            row = 2
            for col, (_field, title, _type) in enumerate(COLUMNS):
                sheet.write(row, col, title, bold)
            totals = {}
            for line in wizard.line_ids:
                row += 1
                for col, (field, _title, ftype) in enumerate(COLUMNS):
                    value = line[field]
                    if ftype == "many2one":
                        value = value.display_name or ""
                    elif ftype == "selection":
                        value = dict(line._fields[field].selection).get(value, "")
                    if ftype == "monetario":
                        sheet.write(row, col, value, monetario)
                        totals[col] = totals.get(col, 0.0) + value
                    else:
                        sheet.write(row, col, value)
            row += 1
            sheet.write(row, 0, "Total", bold)
            for col, value in totals.items():
                sheet.write(row, col, value, monetario_bold)

            if wizard.show_balance:
                row += 2
                summary = (
                    ("Mercancía en tránsito (informe)", wizard.goods_total),
                    ("Saldo contable %s" % (wizard.goods_accounts or ""), wizard.goods_balance),
                    ("Diferencia mercancía", wizard.goods_difference),
                    ("Gastos en tránsito (informe)", wizard.cost_total),
                    ("Saldo contable %s" % (wizard.cost_accounts or ""), wizard.cost_balance),
                    ("Diferencia gastos", wizard.cost_difference),
                    ("Saldo en «Solo control» (sin asientos)", wizard.control_total),
                )
                for title, value in summary:
                    sheet.write(row, 0, title, bold)
                    sheet.write(row, 2, value, monetario)
                    row += 1
            sheet.set_column(0, 7, 18)
            sheet.set_column(8, len(COLUMNS), 16)
