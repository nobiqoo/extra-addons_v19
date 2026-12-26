"""Private design references; binary contents never belong in chat history or metadata."""
import base64
import binascii
import io
import warnings
from pathlib import PurePosixPath
from urllib.parse import quote

from PIL import Image, UnidentifiedImageError, WebPImagePlugin

from odoo import api, fields, models, _
from odoo.exceptions import AccessError, ValidationError
from odoo.tools.pdf import PdfReader, PdfReadError


MAX_REFERENCES = 3
MAX_FILE_BYTES = 10 * 1024 * 1024
MAX_TOTAL_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 20
MAX_IMAGE_PIXELS = 20_000_000
IMAGE_TYPES = {'.png': ('PNG', 'image/png'), '.jpg': ('JPEG', 'image/jpeg'),
               '.jpeg': ('JPEG', 'image/jpeg'), '.webp': ('WEBP', 'image/webp')}


def reference_limits():
    return {'count': MAX_REFERENCES, 'file_bytes': MAX_FILE_BYTES, 'total_bytes': MAX_TOTAL_BYTES,
            'pdf_pages': MAX_PDF_PAGES, 'extensions': [*IMAGE_TYPES, '.pdf']}


def validated_file(name, data):
    if not isinstance(name, str) or not name.strip() or len(name) > 255 or any(ord(char) < 32 for char in name):
        raise ValidationError(_('Escriba un nombre de archivo de hasta 255 caracteres.'))
    name = PurePosixPath(name.replace('\\', '/')).name.strip()
    extension = PurePosixPath(name).suffix.lower()
    if extension not in {*IMAGE_TYPES, '.pdf'}:
        raise ValidationError(_('Adjunte una imagen PNG, JPG, WEBP o un PDF.'))
    if not isinstance(data, (str, bytes)) or not data or len(data) > ((MAX_FILE_BYTES + 2) // 3) * 4:
        raise ValidationError(_('Cada referencia debe tener contenido y pesar como máximo 10 MB.'))
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ValidationError(_('El archivo adjunto no tiene una codificación válida.')) from error
    if not raw or len(raw) > MAX_FILE_BYTES:
        raise ValidationError(_('Cada referencia debe tener contenido y pesar como máximo 10 MB.'))
    width = height = pages = 0
    if extension == '.pdf':
        try:
            if b'%PDF-' not in raw[:1024]:
                raise ValueError('Missing PDF header')
            reader = PdfReader(io.BytesIO(raw), strict=False)
            if reader.is_encrypted:
                raise ValidationError(_('Adjunte un PDF sin contraseña.'))
            pages = len(reader.pages)
            if not 1 <= pages <= MAX_PDF_PAGES:
                raise ValidationError(_('La referencia PDF debe tener entre 1 y 20 páginas.'))
        except (PdfReadError, ValueError, TypeError, KeyError, OSError) as error:
            raise ValidationError(_('No se pudo leer el PDF. Vuelva a exportarlo y adjuntarlo.')) from error
        mimetype = 'application/pdf'
    else:
        try:
            # Odoo disables Pillow's automatic plugin discovery; register WebP explicitly.
            if extension == '.webp' and not WebPImagePlugin.SUPPORTED:
                raise ValidationError(_('Este servidor no admite WEBP. Adjunte la referencia como PNG o JPG.'))
            with warnings.catch_warnings():
                warnings.simplefilter('error', Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(raw)) as image:
                    width, height = image.size
                    if width * height > MAX_IMAGE_PIXELS:
                        raise ValidationError(_('La imagen debe tener como máximo 20 millones de píxeles.'))
                    expected_format, mimetype = IMAGE_TYPES[extension]
                    if image.format != expected_format:
                        raise ValidationError(_('La extensión de la imagen no coincide con su contenido.'))
                    image.verify()
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombWarning, Image.DecompressionBombError) as error:
            raise ValidationError(_('La imagen no se puede leer. Adjunte un PNG, JPG o WEBP válido.')) from error
    return {'name': name, 'data': base64.b64encode(raw), 'mimetype': mimetype,
            'file_size': len(raw), 'page_count': pages, 'image_width': width, 'image_height': height}


class BiAiReference(models.Model):
    _name = 'bi.ai.reference'
    _description = 'Referencia visual privada del asistente BI'
    _order = 'id'

    session_id = fields.Many2one('bi.ai.session', required=True, readonly=True, ondelete='cascade', index=True)
    name = fields.Char(required=True, readonly=True)
    mimetype = fields.Char(required=True, readonly=True)
    file_size = fields.Integer(required=True, readonly=True)
    page_count = fields.Integer(readonly=True)
    image_width = fields.Integer(readonly=True)
    image_height = fields.Integer(readonly=True)
    # Keep the document on its protected model, with no public attachment or filestore dependency.
    data = fields.Binary(required=True, readonly=True, attachment=False, prefetch=False)

    @api.model_create_multi
    def create(self, vals_list):
        self.check_access('create')
        session_ids = []
        for vals in vals_list:
            if type(vals.get('session_id')) is not int or vals['session_id'] <= 0:
                raise ValidationError(_('Seleccione una conversación para la referencia.'))
            session_ids.append(vals['session_id'])
        sessions = self.env['bi.ai.session'].browse(sorted(set(session_ids))).exists()
        if len(sessions) != len(set(session_ids)):
            raise ValidationError(_('La conversación de la referencia no existe.'))
        for session in sessions:
            session._lock()
        counts = {session.id: len(session.reference_ids) for session in sessions}
        sizes = {session.id: sum(session.reference_ids.mapped('file_size')) for session in sessions}
        prepared = []
        for vals in vals_list:
            session_id = vals['session_id']
            if counts[session_id] >= MAX_REFERENCES:
                raise ValidationError(_('Puede adjuntar hasta 3 referencias por conversación.'))
            content = validated_file(vals.get('name'), vals.get('data'))
            counts[session_id] += 1
            sizes[session_id] += content['file_size']
            if sizes[session_id] > MAX_TOTAL_BYTES:
                raise ValidationError(_('Las referencias de la conversación no pueden superar 20 MB en total.'))
            prepared.append({'session_id': session_id, **content})
        references = super().create(prepared)
        sessions._invalidate_reference_proposal()
        return references

    def write(self, vals):
        raise AccessError(_('Para cambiar una referencia, quítela y adjunte el archivo nuevo.'))

    def unlink(self):
        self.check_access('unlink')
        sessions = self.mapped('session_id').sorted('id')
        for session in sessions:
            session._lock()
        result = super().unlink()
        sessions._invalidate_reference_proposal()
        return result

    def _metadata(self):
        self.ensure_one()
        self.check_access('read')
        url = f'/web/content/bi.ai.reference/{self.id}/data/{quote(self.name, safe="")}'
        return {'id': self.id, 'name': self.name, 'mimetype': self.mimetype, 'size': self.file_size,
                'pages': self.page_count, 'width': self.image_width, 'height': self.image_height,
                'url': url, 'download_url': url + '?download=1',
                'thumbnail_url': f'/web/image/bi.ai.reference/{self.id}/data?width=120&height=84' if self.mimetype.startswith('image/') else False}

    def _openai_content(self):
        self.ensure_one()
        self.check_access('read')
        encoded = self.with_context(bin_size=False, bin_size_data=False).data
        if isinstance(encoded, bytes):
            encoded = encoded.decode('ascii')
        uri = f'data:{self.mimetype};base64,{encoded}'
        if self.mimetype == 'application/pdf':
            return {'type': 'input_file', 'filename': self.name, 'file_data': uri}
        return {'type': 'input_image', 'image_url': uri, 'detail': 'high'}
