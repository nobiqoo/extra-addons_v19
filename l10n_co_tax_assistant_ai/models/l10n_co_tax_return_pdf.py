# -*- coding: utf-8 -*-
"""
Draft PDF of a return on the official form of the authority: the values of the lines are written
on the blank form published by the DIAN (positions stored per form line and in the form's layout),
with a "draft" watermark. Nothing here is meant for filing: the return is filed in MUISCA.
"""
import base64
import io
import json
from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools import file_open, format_datetime
from odoo.tools.pdf import PdfFileReader, PdfFileWriter

WATERMARK = 'BORRADOR — NO VÁLIDO PARA PRESENTACIÓN'
TREATY_CONCEPTS = ('wh_foreign_treaty',)


def _amount(value):
    return '{:,.0f}'.format(value).replace(',', '.')


class L10nCoTaxReturn(models.Model):
    _inherit = 'l10n_co.tax.return'

    has_pdf_template = fields.Boolean(related='form_id.has_pdf_template')

    def action_draft_pdf(self):
        """Generate the draft on the official form, attach it to the return and download it."""
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_('Calcule la declaración antes de generar el borrador.'))
        content = self._render_draft_pdf()
        name = _('Borrador %s.pdf', self.name).replace('/', '-')
        attachment = self.env['ir.attachment'].create({
            'name': name, 'raw': content, 'mimetype': 'application/pdf',
            'res_model': self._name, 'res_id': self.id,
        })
        self.message_post(body=_('Borrador del formulario oficial generado.'), attachment_ids=attachment.ids)
        return {'type': 'ir.actions.act_url', 'url': f'/web/content/{attachment.id}?download=true', 'target': 'self'}

    # ── Render ───────────────────────────────────────────────────────────

    def _get_pdf_template(self):
        form = self.form_id
        if form.pdf_template:
            return base64.b64decode(form.pdf_template)
        if form.pdf_template_path:
            with file_open(form.pdf_template_path, 'rb') as handle:
                return handle.read()
        raise UserError(_('El formulario %s no tiene plantilla PDF oficial.', form.display_name))

    def _get_declarant_values(self):
        nit, dv = self._get_company_nit()
        return {'year': str(self.year), 'period': '%02d' % self.period, 'vat': nit, 'dv': dv,
                'name': (self.company_id.partner_id.name or '').upper()}

    def _render_draft_pdf(self):
        self.ensure_one()
        from reportlab.lib.colors import Color
        from reportlab.pdfbase.pdfmetrics import stringWidth
        from reportlab.pdfgen import canvas

        reader = PdfFileReader(io.BytesIO(self._get_pdf_template()), strict=False)
        layout = json.loads(self.form_id.pdf_layout or '{}')
        pages = {}  # page index -> list of (kind, data)
        values = defaultdict(list)
        for line in self.line_ids.filtered(lambda l: not l.display_type and l.form_line_id.pdf_page >= 0):
            if not line.amount:
                continue
            form_line = line.form_line_id
            values[form_line.pdf_page].append((form_line.pdf_x, form_line.pdf_y, form_line.pdf_width, _amount(line.amount)))
        header = self._get_declarant_values()
        texts = defaultdict(list)
        for key, position in (layout.get('header') or {}).items():
            page, x, y, size = position[:4]
            if key.startswith('periodicity_'):
                if key == 'periodicity_%s' % self.periodicity:
                    texts[page].append((x, y, size, 'X'))
            elif header.get(key):
                texts[page].append((x, y, size, header[key]))
        detail_rows = self._get_sheet2_detail_rows() if layout.get('sheet2_detail') else []
        used_pages = {0} | set(values) | set(texts)
        if detail_rows:
            used_pages.add(1)
        stamp = _('Borrador generado en Odoo el %(date)s por %(user)s · %(name)s · versión %(version)s · %(state)s',
                  date=format_datetime(self.env, fields.Datetime.now()), user=self.env.user.name, name=self.name,
                  version=self.version, state=dict(self._fields['state'].selection)[self.state])

        writer = PdfFileWriter()
        for index in sorted(used_pages):
            if index >= len(reader.pages):
                continue
            page = reader.pages[index]
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            buffer = io.BytesIO()
            sheet = canvas.Canvas(buffer, pagesize=(width, height))
            sheet.setFillColor(Color(0.05, 0.1, 0.45))
            for x, y, w, text in values[index]:
                size = 8
                while size > 5 and w and stringWidth(text, 'Helvetica', size) > w:
                    size -= 0.5
                sheet.setFont('Helvetica', size)
                sheet.drawRightString(x, height - y, text)
            for x, y, size, text in texts[index]:
                sheet.setFont('Helvetica-Bold' if text == 'X' else 'Helvetica', size)
                sheet.drawString(x, height - y, text)
            if index == 1 and detail_rows:
                self._draw_sheet2_detail(sheet, height, layout['sheet2_detail'], detail_rows)
            # Marca de agua y sello del borrador
            sheet.saveState()
            sheet.setFillColor(Color(0.85, 0.1, 0.1, alpha=0.18))
            sheet.setFont('Helvetica-Bold', 24)
            sheet.translate(width / 2, height / 2)
            sheet.rotate(35)
            sheet.drawCentredString(0, 0, WATERMARK)
            sheet.restoreState()
            sheet.setFillColor(Color(0.75, 0.05, 0.05))
            sheet.setFont('Helvetica', 6.5)
            sheet.drawCentredString(width / 2, 8, stamp)
            sheet.save()
            overlay = PdfFileReader(io.BytesIO(buffer.getvalue()), strict=False)
            page.merge_page(overlay.pages[0])
            writer.add_page(page)
        output = io.BytesIO()
        writer.write(output)
        return output.getvalue()

    # ── Hoja 2 del F350: detalle de pagos al exterior ────────────────────

    def _get_sheet2_detail_rows(self):
        """One row per foreign third party: (treaty, person type, country, base, rate, withholding)."""
        bases = self.line_ids.filtered(lambda l: l.code in ('55', '56', '109', '110')).move_line_ids
        taxes = self.line_ids.filtered(lambda l: l.code in ('57', '58', '111', '112')).move_line_ids
        rows = defaultdict(lambda: [0.0, 0.0])
        for aml in bases:
            concept = aml.tax_ids.l10n_co_tax_concept_id.filtered(lambda c: c.code in ('wh_foreign', 'wh_foreign_treaty'))[:1]
            rows[(aml.partner_id.commercial_partner_id, concept.code in TREATY_CONCEPTS)][0] += aml.balance
        for aml in taxes:
            concept = aml.l10n_co_tax_concept_id or aml.tax_line_id.l10n_co_tax_concept_id
            rows[(aml.partner_id.commercial_partner_id, concept.code in TREATY_CONCEPTS)][1] -= aml.balance
        result = []
        for (partner, treaty), (base, withholding) in sorted(rows.items(), key=lambda item: item[0][0].name or ''):
            if not base and not withholding:
                continue
            result.append({
                'treaty': _('CON CONVENIO') if treaty else _('SIN CONVENIO'),
                'person': 'PJ' if partner.is_company else 'PN',
                'country': (partner.country_id.name or '').upper(),
                'code': partner.country_id.code or '',
                'base': _amount(base), 'rate': ('%.2f' % (withholding / base * 100)).replace('.', ',') if base else '',
                'withholding': _amount(withholding),
            })
        return result[:45]

    def _draw_sheet2_detail(self, sheet, height, detail, rows):
        cols = []
        for x in detail['cols']:
            if not cols or x - cols[-1] > 2:
                cols.append(x)
        # 141 a países | 142 concepto | 143 tipo | 144 país | cód. | 145 base | 146 tarifa | 147 retención
        # Bordes: n.° | 141 | 142 | 143 | 144 | cód. | 145 | 146 | 147
        if len(cols) < 10:
            return
        left = {'treaty': cols[2], 'person': cols[4], 'country': cols[5], 'code': cols[6]}
        right = {'base': cols[8], 'rate': cols[9], 'withholding': cols[-1]}
        sheet.setFont('Helvetica', 6.5)
        for row, y in zip(rows, detail['rows']):
            for key, x in left.items():
                sheet.drawString(x + 2, height - y, row[key][:40])
            for key, x in right.items():
                sheet.drawRightString(x - 3, height - y, row[key])
