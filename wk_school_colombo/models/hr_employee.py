# -*- coding: utf-8 -*-
from odoo import fields, models


class HrEmployee(models.Model):
    """Firma del docente para el certificado del Programa Avanzado.

    Sesión 3 Colombo, punto 11: el certificado trae automáticamente la firma
    del docente de la Clase ofertada, cuando está cargada.
    """

    _inherit = 'hr.employee'

    colombo_signature = fields.Image(
        string="Firma del docente", max_width=600, max_height=200,
        help="Se imprime en el certificado del Programa Avanzado de las "
             "clases que dicta este docente.")
