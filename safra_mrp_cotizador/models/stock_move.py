# -*- coding: utf-8 -*-
from odoo import fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    # Medidas de corte por pieza (equivalen a WOR1 U_Ancho / U_Alto / U_TipoCorte de SAP).
    safra_tipo_pieza = fields.Selection([
        ('tela', 'Tela'),
        ('cenefa', 'Cenefa en tela'),
        ('tubo', 'Tubo'),
        ('perfil', 'Perfil / riel'),
        ('mecanismo', 'Mecanismo'),
        ('soporte', 'Soporte'),
        ('terminal', 'Terminal'),
        ('cabezal', 'Cabezal'),
        ('motor', 'Motor'),
        ('kit', 'Kit / accesorio'),
    ], string='Pieza Safra', copy=False)
    safra_tipo_corte = fields.Char(
        string='Código de corte', copy=False, index=True,
        help='Código único de la pieza (PP-OP-LÍNEA); KISS lo usa como U_TipoCorte para '
             'reencontrar el componente al informar el consumo.')
    safra_corte = fields.Char(
        string='Tipo de corte', copy=False,
        help='normal, atravesado, anadido, panos, bajo_falso… (resultado del cotizador).')
    safra_ancho_corte = fields.Float(string='Ancho de corte (m)', digits=(12, 3), copy=False)
    safra_alto_corte = fields.Float(string='Alto / largo de corte (m)', digits=(12, 3), copy=False)
    safra_anadidos = fields.Integer(string='Añadidos', copy=False)
    safra_cantidad_piezas = fields.Integer(string='Piezas por unidad', default=1, copy=False)
    safra_es_reproceso = fields.Boolean(string='Reproceso', copy=False)
