# -*- coding: utf-8 -*-
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    dian_intake_send_acknowledgment = fields.Boolean(
        'Acuse de FE recibidas por correo',
        help='Responder automáticamente al remitente cuando una factura electrónica '
             'de proveedor que llega por correo (Bandeja FE Proveedor) se registra '
             'en Facturas DIAN.')
