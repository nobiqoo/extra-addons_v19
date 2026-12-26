# -*- coding: utf-8 -*-
import base64
import time

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import consteq
from odoo.tools.misc import hmac

from .apk_info import read_apk_info, read_ipa_info

DOWNLOAD_PAGE = '/ff/app/android'
DOWNLOAD_FILES = {'android': '/ff/app/android/download', 'ios': '/ff/app/ios/download'}
DOWNLOAD_FILE = DOWNLOAD_FILES['android']
TICKET_SCOPE = 'odone_field_force.apk_download'
TICKET_MINUTES = 10


class FfAppRelease(models.Model):
    _name = 'ff.app.release'
    _description = 'Versión de la app (Android o iPhone)'
    _order = 'version_code desc, id desc'

    name = fields.Char(
        string='Versión',
        help="Se lee del archivo al subirlo. Es lo que ve la persona, por ejemplo 0.1.0.")
    platform = fields.Selection(
        [('android', 'Android'), ('ios', 'iPhone')], string='Plataforma',
        default='android', required=True, readonly=True,
        help="Se deduce del archivo: .apk es Android, .ipa es iPhone.")
    version_code = fields.Integer(
        string='Número de versión',
        help="Número interno de la versión (versionCode en Android, número de compilación en "
             "iPhone). En Android la app ofrece actualizar cuando la versión publicada tiene un "
             "número mayor que el de la instalada.")
    package_name = fields.Char(string='Identificador de la app', readonly=True)
    # El campo se llama apk por historia: guarda el .apk de Android o el .ipa de iPhone.
    apk = fields.Binary(string='Archivo (.apk o .ipa)', attachment=True, required=True)
    apk_filename = fields.Char(string='Nombre del archivo')
    file_size = fields.Integer(string='Tamaño (bytes)', readonly=True)
    file_size_label = fields.Char(string='Tamaño', compute='_compute_file_size_label')
    notes = fields.Text(string='Novedades', help="Se muestra en la página de descarga.")
    published = fields.Boolean(
        string='Publicada', default=True,
        help="Solo las versiones publicadas se ofrecen para descargar. De cada plataforma se "
             "entrega la de mayor número.")
    is_current = fields.Boolean(string='Es la que se descarga', compute='_compute_is_current')
    download_url = fields.Char(string='Página de descarga', compute='_compute_download_url')

    @api.depends('file_size')
    def _compute_file_size_label(self):
        for release in self:
            release.file_size_label = '%.1f MB' % (release.file_size / 1048576.0) if release.file_size else False

    @api.depends('published', 'version_code', 'platform')
    def _compute_is_current(self):
        current = {platform: self._current(platform) for platform in DOWNLOAD_FILES}
        for release in self:
            release.is_current = bool(release.id) and release == current[release.platform or 'android']

    def _compute_download_url(self):
        base = self.get_base_url()
        for release in self:
            release.download_url = base + DOWNLOAD_PAGE

    @api.depends('name', 'version_code', 'platform')
    def _compute_display_name(self):
        labels = dict(self._fields['platform']._description_selection(self.env))
        for release in self:
            release.display_name = _(
                "%(platform)s %(name)s (%(code)s)", platform=labels.get(release.platform or 'android'),
                name=release.name or '?', code=release.version_code)

    # ------------------------------------------------------------------
    # Lectura del archivo
    # ------------------------------------------------------------------
    @api.model
    def _apk_values(self, apk_b64):
        """Valores que se deducen del archivo. Lanza UserError si no es un APK ni un IPA."""
        try:
            content = base64.b64decode(apk_b64)
        except ValueError:
            raise UserError(_("El archivo no es un APK de Android ni un IPA de iPhone."))
        platform = 'android'
        try:
            info = read_apk_info(content)
        except ValueError:
            try:
                info = read_ipa_info(content)
            except ValueError:
                raise UserError(_("El archivo no es un APK de Android ni un IPA de iPhone."))
            platform = 'ios'
        values = {'file_size': len(content), 'platform': platform}
        if info.get('version_name'):
            values['name'] = info['version_name']
        if info.get('version_code'):
            values['version_code'] = info['version_code']
        if info.get('package'):
            values['package_name'] = info['package']
        return values

    @api.onchange('apk')
    def _onchange_apk(self):
        if self.apk:
            self.update(self._apk_values(self.apk))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get('apk'):
                vals.update(self._apk_values(vals['apk']))
            if not vals.get('name'):
                raise UserError(_("No se pudo leer la versión del archivo. Escríbala en el campo Versión."))
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('apk'):
            vals = dict(vals, **self._apk_values(vals['apk']))
        return super().write(vals)

    # ------------------------------------------------------------------
    # Lo que se ofrece para descargar
    # ------------------------------------------------------------------
    @api.model
    def _current(self, platform='android'):
        """La versión que se entrega de una plataforma: la publicada de mayor número."""
        return self.sudo().search([('published', '=', True), ('platform', '=', platform)], limit=1)

    @api.model
    def _release_info(self, platform='android'):
        """Datos de la versión vigente, o False si no hay. Solo se entregan a quien ya se
        identificó: van en la descarga de la jornada y en la respuesta del tiquete."""
        release = self._current(platform)
        if not release:
            return False
        return {
            'version': release.name,
            'code': release.version_code,
            'size': release.file_size,
            'notes': release.notes or '',
        }

    # -- tiquete de descarga -------------------------------------------------
    # El archivo no es público. Un usuario de Odoo lo baja con su sesión; un usuario de campo
    # (que no tiene usuario de Odoo) se identifica con documento y PIN y recibe un tiquete:
    # un enlace firmado que vence en pocos minutos y que el navegador puede descargar normalmente.
    @api.model
    def _ticket_signature(self, payload):
        return hmac(self.env(su=True), TICKET_SCOPE, payload)

    @api.model
    def _download_ticket(self, field_user):
        payload = '%d.%d' % (field_user.id, int(time.time()) + TICKET_MINUTES * 60)
        return '%s.%s' % (payload, self._ticket_signature(payload))

    @api.model
    def _check_ticket(self, ticket):
        """Verdadero si el tiquete es auténtico, no venció y su usuario de campo sigue activo."""
        try:
            user_id, expires, signature = (ticket or '').split('.')
            user_id, expires = int(user_id), int(expires)
        except ValueError:
            return False
        if not consteq(signature, self._ticket_signature('%d.%d' % (user_id, expires))):
            return False
        if expires < time.time():
            return False
        return bool(self.env['ff.field.user'].sudo().browse(user_id).exists().active)

    @api.model
    def _download_url(self, field_user, platform='android'):
        return '%s?ticket=%s' % (DOWNLOAD_FILES[platform], self._download_ticket(field_user))

    def action_open_download_page(self):
        return {'type': 'ir.actions.act_url', 'url': DOWNLOAD_PAGE, 'target': 'new'}
