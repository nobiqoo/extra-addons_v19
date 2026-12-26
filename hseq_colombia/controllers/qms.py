# -*- coding: utf-8 -*-
"""Descarga de documentos del listado maestro con sello de copia no controlada (ISO 9001, 7.5.3)."""
import base64
import io
import logging

from odoo import fields, http
from odoo.http import request, content_disposition
from odoo.tools.pdf import PdfFileReader, PdfFileWriter

_logger = logging.getLogger(__name__)


def stamp_uncontrolled_copy(pdf_bytes, text):
    """Pone una marca diagonal y un pie con ``text`` en cada página del PDF."""
    from reportlab.lib import colors  # noqa: PLC0415
    from reportlab.pdfgen import canvas  # noqa: PLC0415

    original = PdfFileReader(io.BytesIO(pdf_bytes), strict=False, overwriteWarnings=False)
    packet = io.BytesIO()
    can = canvas.Canvas(packet)
    for index in range(original.getNumPages()):
        page = original.getPage(index)
        width = float(abs(page.mediaBox.getWidth()))
        height = float(abs(page.mediaBox.getHeight()))
        can.setPageSize((width, height))
        can.saveState()
        can.setFillColor(colors.Color(0.8, 0.1, 0.1, alpha=0.18))
        can.setFont('Helvetica-Bold', 44)
        can.translate(width / 2, height / 2)
        can.rotate(45)
        can.drawCentredString(0, 0, 'COPIA NO CONTROLADA')
        can.restoreState()
        can.setFillColor(colors.Color(0.7, 0.1, 0.1))
        can.setFont('Helvetica', 7)
        can.drawCentredString(width / 2, 12, text)
        can.showPage()
    can.save()
    marks = PdfFileReader(packet, overwriteWarnings=False)
    writer = PdfFileWriter()
    for index in range(original.getNumPages()):
        writer.addPage(original.getPage(index))
        new_page = writer.getPage(-1)
        if '/Annots' in new_page:
            del new_page['/Annots']
        new_page.mergePage(marks.getPage(index))
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


class QmsDocumentController(http.Controller):

    @http.route('/hseq/qms/document/<int:document_id>/download', type='http', auth='user')
    def download_document(self, document_id, **kw):
        document = request.env['qms.document'].browse(document_id).exists()
        if not document:
            return request.not_found()
        document.check_access('read')
        if not document.attachment:
            return request.not_found()
        data = base64.b64decode(document.attachment)
        filename = document.attachment_name or '%s_v%s' % (document.code, document.version)
        if filename.lower().endswith('.pdf') or data[:4] == b'%PDF':
            now = fields.Datetime.context_timestamp(document, fields.Datetime.now())
            text = 'COPIA NO CONTROLADA – %s v%s – descargada por %s el %s. Consulte la versión vigente en Odoo.' % (
                document.code, document.version, request.env.user.name, now.strftime('%Y-%m-%d %H:%M'))
            try:
                data = stamp_uncontrolled_copy(data, text)
            except Exception:  # noqa: BLE001 - un PDF dañado se entrega sin sello antes que fallar
                _logger.warning('No se pudo sellar el documento %s', document.display_name, exc_info=True)
        document.sudo().message_post(body='Copia no controlada descargada por %s.' % request.env.user.name)
        headers = [('Content-Type', 'application/pdf' if data[:4] == b'%PDF' else 'application/octet-stream'),
                   ('Content-Disposition', content_disposition(filename))]
        return request.make_response(data, headers=headers)
