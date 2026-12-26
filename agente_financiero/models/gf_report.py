# -*- coding: utf-8 -*-
"""
Reports generated from the chat of the Agente Financiero (tools gf_generar_informe and
gf_exportar_informe): the figures come from the engine or from the financial reports of
Odoo, the AI only writes the commentary. Each report keeps its PDF and Excel files, which
the agent hands over as download links.
"""
import io

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .gf_tools import fmt_money

SECTIONS = [
    ('indicadores', 'Indicadores y salud financiera'),
    ('resultados', 'Estado de resultados'),
    ('balance', 'Situación financiera'),
    ('flujo_caja', 'Flujo de caja 13 semanas'),
    ('recomendaciones', 'Recomendaciones'),
]
FINANCIAL_REPORTS = {
    'resultados': ('gf_report_pl', 'Estado de resultados'),
    'situacion_financiera': ('gf_report_bs', 'Estado de situación financiera'),
    'flujo_efectivo': ('gf_report_cf', 'Estado de flujo de efectivo'),
    'ebitda': ('gf_report_ebitda', 'Modelo EBITDA y flujo de caja libre'),
}
ZONE_LABELS = {'sana': 'Sana', 'atencion': 'Atención', 'riesgo': 'Riesgo', 'sin_dato': 'Sin dato'}
XLSX_MIMETYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'


class GfReport(models.Model):
    _name = 'gf.report'
    _description = 'Informe del Agente Financiero'
    _order = 'create_date desc, id desc'

    name = fields.Char('Informe', required=True)
    kind = fields.Selection([('gerencial', 'Informe gerencial'), ('financiero', 'Informe financiero')],
                            'Tipo', required=True, default='gerencial')
    company_id = fields.Many2one('res.company', 'Compañía', required=True, default=lambda self: self.env.company,
                                 index=True)
    user_id = fields.Many2one('res.users', 'Solicitado por', required=True, default=lambda self: self.env.user,
                              index=True)
    date_from = fields.Date('Desde')
    date_to = fields.Date('Hasta')
    period_label = fields.Char('Período')
    sections = fields.Char('Secciones', help='Secciones del informe gerencial, separadas por coma.')
    summary = fields.Text('Resumen ejecutivo')
    comments = fields.Json('Comentarios por sección')
    recommendations = fields.Json('Recomendaciones del agente')
    data = fields.Json('Datos', help='Cifras del motor financiero con las que se armó el informe.')
    pdf_id = fields.Many2one('ir.attachment', 'PDF', readonly=True, ondelete='set null')
    xlsx_id = fields.Many2one('ir.attachment', 'Excel', readonly=True, ondelete='set null')
    conversation = fields.Char('Conversación', readonly=True)

    # ── Files ───────────────────────────────────────────────────────────────

    def _attach(self, content, file_name, mimetype):
        self.ensure_one()
        return self.env['ir.attachment'].create({
            'name': file_name, 'raw': content, 'mimetype': mimetype,
            'res_model': self._name, 'res_id': self.id,
        })

    @api.model
    def _download_url(self, attachment):
        return f'/web/content/{attachment.id}?download=true' if attachment else False

    def _file_name(self, extension):
        self.ensure_one()
        return f"{self.name} - {self.company_id.name}.{extension}".replace('/', '-')

    def _render_files(self, formats=('pdf', 'xlsx')):
        for report in self:
            if 'pdf' in formats:
                pdf, _type = self.env['ir.actions.report']._render_qweb_pdf(
                    'agente_financiero.action_report_gf_report', report.ids)
                report.pdf_id = report._attach(pdf, report._file_name('pdf'), 'application/pdf')
            if 'xlsx' in formats:
                report.xlsx_id = report._attach(report._render_xlsx(), report._file_name('xlsx'), XLSX_MIMETYPE)

    def _render_xlsx(self):
        """Excel with one sheet per section, with the figures of the engine."""
        self.ensure_one()
        import xlsxwriter  # noqa: PLC0415 - external dependency of the module
        output = io.BytesIO()
        book = xlsxwriter.Workbook(output, {'in_memory': True})
        title = book.add_format({'bold': True, 'font_size': 14})
        head = book.add_format({'bold': True, 'bg_color': '#E9ECEF', 'border': 1})
        money = book.add_format({'num_format': '#,##0', 'border': 1})
        text = book.add_format({'border': 1, 'text_wrap': True, 'valign': 'top'})
        data = self.data or {}

        def table(sheet, row, headers, rows, widths):
            for col, (header, width) in enumerate(zip(headers, widths)):
                sheet.set_column(col, col, width)
                sheet.write(row, col, header, head)
            for values in rows:
                row += 1
                for col, value in enumerate(values):
                    sheet.write(row, col, value, money if isinstance(value, (int, float)) else text)
            return row + 2

        sheet = book.add_worksheet(_('Resumen'))
        sheet.set_column(0, 0, 110)
        sheet.write(0, 0, self.name, title)
        sheet.write(1, 0, f"{self.company_id.name} · {self.period_label or ''}")
        row = 3
        for label, value in ((_('Resumen ejecutivo'), self.summary),
                             (_('Recomendaciones'), '\n'.join(f'• {r}' for r in self.recommendations or []))):
            if value:
                sheet.write(row, 0, label, head)
                sheet.write(row + 1, 0, value, text)
                row += 3

        sections = (self.sections or '').split(',')
        if (ind := data.get('indicadores')) and 'indicadores' in sections:
            sheet = book.add_worksheet(_('Indicadores'))
            sheet.write(0, 0, _('Puntaje de salud financiera: %s / 100 (%s)', ind.get('puntaje_salud'),
                                ZONE_LABELS.get(ind.get('zona_salud'), '')), title)
            table(sheet, 2, [_('Categoría'), _('Indicador'), _('Valor'), _('Zona'), _('Mes anterior'),
                             _('Año anterior'), _('Presupuesto'), _('Meta'), _('Qué significa')],
                  [[r['category_name'], r['name'], r['value_fmt'], ZONE_LABELS.get(r['zone'], r['zone']),
                    r['prev_fmt'], r['ly_fmt'], r['budget_fmt'], r['target_fmt'], r['simple_text']]
                   for r in ind.get('indicadores', []) if r.get('zone') != 'sin_dato'],
                  [22, 32, 14, 11, 14, 14, 14, 14, 60])
        if res := data.get('resultados'):
            sheet = book.add_worksheet(_('Resultados'))
            sheet.write(0, 0, _('Estado de resultados %s a %s', res.get('desde'), res.get('hasta')), title)
            table(sheet, 2, [_('Concepto'), _('Período'), _('Período anterior'), _('Año anterior')],
                  [[line['concepto'], line['actual'], line['periodo_anterior'], line['anio_anterior']]
                   for line in res.get('lineas', [])], [36, 18, 18, 18])
        if bal := data.get('balance'):
            sheet = book.add_worksheet(_('Situación financiera'))
            sheet.write(0, 0, _('Situación financiera al %s', bal.get('fecha')), title)
            rows = []
            for group, items in (bal.get('grupos') or {}).items():
                rows += [[group.replace('_', ' ').capitalize(), item['rubro'], item['value']] for item in items]
            rows += [[_('Total'), key.replace('_', ' ').capitalize(), value]
                     for key, value in (bal.get('totales') or {}).items()]
            table(sheet, 2, [_('Grupo'), _('Rubro'), _('Saldo')], rows, [24, 44, 18])
        if cash := data.get('flujo_caja'):
            sheet = book.add_worksheet(_('Flujo de caja'))
            sheet.write(0, 0, _('Flujo de caja 13 semanas'), title)
            table(sheet, 2, [_('Semana'), _('Saldo inicial'), _('Entradas'), _('Salidas'), _('Saldo final')],
                  [[w['label'], w['opening'], w['inflows'], w['outflows'], w['closing']]
                   for w in cash.get('weeks', [])], [18, 18, 18, 18, 18])
        book.close()
        return output.getvalue()

    # ── Report data for QWeb ────────────────────────────────────────────────

    def _section_list(self):
        self.ensure_one()
        chosen = (self.sections or '').split(',')
        return [(code, label) for code, label in SECTIONS if code in chosen]

    def _bar_width(self, value, values):
        top = max([abs(v or 0.0) for v in values] or [0.0])
        return round(abs(value or 0.0) * 100 / top) if top else 0

    def _fmt(self, value):
        self.ensure_one()
        return fmt_money(value or 0.0, self.company_id.currency_id.symbol or '$')

    def _date_label(self, value):
        return fields.Date.to_date(value).strftime('%d/%m/%Y') if value else ''

    def _zone_label(self, zone):
        return ZONE_LABELS.get(zone, zone or '')

    # ── Actions ─────────────────────────────────────────────────────────────

    def action_download_pdf(self):
        self.ensure_one()
        if not self.pdf_id:
            raise UserError(_("Este informe no tiene PDF."))
        return {'type': 'ir.actions.act_url', 'url': self._download_url(self.pdf_id), 'target': 'self'}

    def action_download_xlsx(self):
        self.ensure_one()
        if not self.xlsx_id:
            raise UserError(_("Este informe no tiene Excel."))
        return {'type': 'ir.actions.act_url', 'url': self._download_url(self.xlsx_id), 'target': 'self'}

    def action_regenerate(self):
        """Render the files again with the stored figures (same report, new layout or files lost)."""
        for report in self.filtered(lambda r: r.kind == 'gerencial'):
            (report.pdf_id | report.xlsx_id).unlink()
            report._render_files()
        return True
