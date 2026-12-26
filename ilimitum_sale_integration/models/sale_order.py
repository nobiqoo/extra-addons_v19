# -*- coding: utf-8 -*-

from odoo import fields, models


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    ilimitum_external_reference = fields.Char(
        string='Referencia externa Ilimitum',
        copy=False,
        index=True,
        readonly=True,
        tracking=True,
        help=(
            'Identificador único de esta orden en el sistema propio de '
            'Ilimitum. Se diligencia automáticamente a través de la '
            'integración de Clientes y Órdenes de Venta y se utiliza '
            'exclusivamente para trazabilidad e idempotencia entre ambos '
            'sistemas. No debe modificarse manualmente.'
        ),
    )
