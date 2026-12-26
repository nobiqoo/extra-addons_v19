# -*- coding: utf-8 -*-
import re

import werkzeug.datastructures
import werkzeug.exceptions

from odoo import models
from odoo.http import request

# Alcance de las claves de API que emite la app SST. Una clave con este alcance solo sirve
# para la API de la app (/api/sst/v1): no abre XML-RPC, JSON-RPC ni sirve como contraseña.
SST_API_SCOPE = 'hseq_colombia.sst_mobile'


class IrHttp(models.AbstractModel):
    _inherit = 'ir.http'

    @classmethod
    def _auth_method_sst_bearer(cls):
        header = request.httprequest.headers.get('Authorization') or ''
        match = re.match(r'^bearer\s+(.+)$', header, re.IGNORECASE)
        uid = match and request.env['res.users.apikeys']._check_credentials(scope=SST_API_SCOPE, key=match.group(1))
        if not uid:
            raise werkzeug.exceptions.Unauthorized(
                'Invalid apikey', www_authenticate=werkzeug.datastructures.WWWAuthenticate('bearer'))
        request.update_env(user=uid)
        cls._auth_method_user()
