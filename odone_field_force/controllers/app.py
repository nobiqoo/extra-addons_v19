# -*- coding: utf-8 -*-
"""Sirve la app móvil (PWA) en /ff/app.

La app son archivos estáticos del módulo. El service worker se entrega desde aquí para
poder darle el alcance /ff/app y para sellarlo con una versión calculada del contenido:
al actualizar el módulo cambia el service worker y los teléfonos descargan la app nueva.
"""
import base64
import hashlib
import json
import os
import re
from urllib.parse import quote

from odoo import http
from odoo.http import content_disposition, request
from odoo.tools import file_open, file_path

APP_STATIC = 'odone_field_force/static/app'
EXTRA_ASSETS = ['/ff/app', '/ff/app/manifest.webmanifest', '/web/static/lib/owl/owl.js']


def _read(name):
    with file_open('%s/%s' % (APP_STATIC, name), 'r') as handle:
        return handle.read()


def _app_assets():
    """Devuelve (versión, lista de URL) de los archivos de la app."""
    root = file_path(APP_STATIC)
    digest = hashlib.sha1()
    urls = []
    for folder, _dirs, files in sorted(os.walk(root)):
        for name in sorted(files):
            full = os.path.join(folder, name)
            relative = os.path.relpath(full, root).replace(os.sep, '/')
            with open(full, 'rb') as handle:
                digest.update(relative.encode())
                digest.update(handle.read())
            if relative not in ('sw.js', 'index.html', 'manifest.webmanifest'):
                urls.append('/%s/%s' % (APP_STATIC, relative))
    return digest.hexdigest()[:12], EXTRA_ASSETS + urls


class FieldForceApp(http.Controller):

    @http.route(['/ff/app', '/ff/app/'], type='http', auth='public', methods=['GET'], save_session=False)
    def app_shell(self, **kwargs):
        version, _urls = _app_assets()
        html = _read('index.html').replace('__VERSION__', version)
        return request.make_response(html, headers=[
            ('Content-Type', 'text/html; charset=utf-8'),
            ('Cache-Control', 'no-cache'),
        ])

    @http.route('/ff/app/sw.js', type='http', auth='public', methods=['GET'], save_session=False)
    def service_worker(self, **kwargs):
        version, urls = _app_assets()
        script = _read('sw.js').replace('__VERSION__', version).replace('"__ASSETS__"', json.dumps(urls))
        return request.make_response(script, headers=[
            ('Content-Type', 'application/javascript; charset=utf-8'),
            ('Service-Worker-Allowed', '/ff/app'),
            ('Cache-Control', 'no-cache'),
        ])

    @http.route('/ff/app/manifest.webmanifest', type='http', auth='public', methods=['GET'], save_session=False)
    def manifest(self, **kwargs):
        return request.make_response(_read('manifest.webmanifest'), headers=[
            ('Content-Type', 'application/manifest+json; charset=utf-8'),
            ('Cache-Control', 'no-cache'),
        ])

    # ------------------------------------------------------------------
    # App instalable: página de descarga y archivos, solo para quien se identifica
    # ------------------------------------------------------------------
    # Extensión y tipo de contenido del archivo de cada plataforma
    RELEASE_FILES = {
        'android': ('apk', 'application/vnd.android.package-archive'),
        'ios': ('ipa', 'application/octet-stream'),
    }

    @staticmethod
    def _is_odoo_user():
        """Hay una sesión de Odoo de un usuario interno (no el público ni uno de portal)."""
        return bool(request.session.uid) and request.env.user._is_internal()

    @http.route('/ff/app/android', type='http', auth='public', methods=['GET'], save_session=False)
    def android_page(self, **kwargs):
        # Con sesión de Odoo se muestra todo. Sin ella, la página solo trae el formulario de
        # documento y PIN: la versión y el enlace se piden a la API después de identificarse.
        authorized = self._is_odoo_user()
        base_url = request.httprequest.url_root.rstrip('/')
        page_url = base_url + '/ff/app/android'
        Release = request.env['ff.app.release'].sudo()
        return request.render('odone_field_force.android_download_page', {
            'authorized': authorized,
            'release': Release._current('android') if authorized else False,
            'ios_release': Release._current('ios') if authorized else False,
            'base_url': base_url,
            'download_url': '/ff/app/android/download',
            'ios_download_url': '/ff/app/ios/download',
            'qr_url': '/report/barcode/?barcode_type=QR&value=%s&width=360&height=360' % quote(page_url, safe=''),
            'company_name': request.env.company.sudo().name,
        }, headers={'Cache-Control': 'no-store'})

    @http.route('/ff/app/android/download', type='http', auth='public', methods=['GET'], save_session=False)
    def android_download(self, ticket=None, **kwargs):
        return self._send_release('android', ticket)

    @http.route('/ff/app/ios/download', type='http', auth='public', methods=['GET'], save_session=False)
    def ios_download(self, ticket=None, **kwargs):
        # El .ipa va sin firmar: se baja en un computador y se firma al instalarlo en el iPhone.
        return self._send_release('ios', ticket)

    def _send_release(self, platform, ticket):
        Release = request.env['ff.app.release'].sudo()
        if not (self._is_odoo_user() or Release._check_ticket(ticket)):
            # Sin sesión ni tiquete vigente: a identificarse.
            return request.redirect('/ff/app/android', code=303)
        release = Release._current(platform)
        if not release:
            raise request.not_found()
        extension, content_type = self.RELEASE_FILES[platform]
        content = base64.b64decode(release.with_context(bin_size=False).apk)
        version = re.sub(r'[^0-9A-Za-z._-]+', '-', release.name or 'app')
        return request.make_response(content, headers=[
            ('Content-Type', content_type),
            ('Content-Disposition', content_disposition('fuerza-de-campo-%s.%s' % (version, extension))),
            ('Content-Length', str(len(content))),
            ('X-Content-Type-Options', 'nosniff'),
            ('Cache-Control', 'no-store'),
        ])
