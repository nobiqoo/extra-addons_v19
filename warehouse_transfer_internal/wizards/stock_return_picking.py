# -*- coding: utf-8 -*-
import logging

from odoo import models

_logger = logging.getLogger(__name__)


class StockReturnPicking(models.TransientModel):
    _inherit = 'stock.return.picking'

    def _prepare_picking_default_values_based_on(self, picking):
        vals = super()._prepare_picking_default_values_based_on(picking)

        # La devolución de un recibo de transferencia interna regresa a tránsito, no a Proveedores
        if picking.is_internal_transfer and picking.picking_type_code == 'incoming':
            transit = self.env['stock.picking']._get_internal_transit_location(picking.company_id)
            if transit:
                vals['location_dest_id'] = transit.id
            else:
                _logger.warning(
                    'Devolución de %s: no se encontró la ubicación de tránsito entre '
                    'almacenes, se usa el destino nativo del wizard.',
                    picking.name,
                )

            vals['is_internal_transfer'] = True
            vals['warehouse_id'] = picking.picking_type_id.warehouse_id.id

        return vals
