# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .safra_kiss_api import UDF_POR_DEFECTO


class SafraProductOption(models.Model):
    _inherit = 'safra.product.option'

    safra_kiss_codigo = fields.Char(
        string='Código KISS / SAP',
        help='Código que espera KISS para esta opción. Para U_GrupoProd: 06 y 31 = tela, 01 y 04 = perfilería.')


class SafraField(models.Model):
    _inherit = 'safra.field'

    safra_kiss_udf = fields.Char(
        string='Campo U_ en KISS',
        help='Nombre del campo del contrato OrderList (DocumentLineDTO) que recibe este campo del cotizador, '
             'p. ej. U_MandoEnrrollable. Vacío: solo se usa el campo U_ por defecto del módulo.')
    safra_kiss_udf_defecto = fields.Char(
        string='Campo U_ por defecto', compute='_compute_safra_kiss_udf_defecto',
        help='Campo de OrderList que recibe este campo según el cruce que trae el módulo. No se edita. '
             'Si se llena «Campo U_ en KISS», el valor viaja también en ese otro campo.')

    @api.depends('code', 'safra_kiss_udf')
    def _compute_safra_kiss_udf_defecto(self):
        por_codigo = {codigo: udf for udf, codigo in UDF_POR_DEFECTO.items()}
        configurados = {
            c.safra_kiss_udf: c for c in self.search([('safra_kiss_udf', 'in', list(UDF_POR_DEFECTO))])}
        for campo in self:
            udf = por_codigo.get(campo.code) or ''
            otro = configurados.get(udf)
            if udf and otro and otro != campo:
                udf = '%s (lo recibe «%s»)' % (udf, otro.name)
            campo.safra_kiss_udf_defecto = udf


class SafraFabric(models.Model):
    _inherit = 'safra.fabric'

    safra_min_retazo_ancho = fields.Float(string='Mín. ancho retazo (m)', digits=(6, 3))
    safra_min_retazo_alto = fields.Float(string='Mín. alto retazo (m)', digits=(6, 3))
    safra_min_final_rollo = fields.Float(string='Mín. final de rollo (m)', digits=(6, 3))
