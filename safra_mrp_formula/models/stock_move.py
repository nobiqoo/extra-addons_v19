# -*- coding: utf-8 -*-
from odoo import api, fields, models


class StockMove(models.Model):
    _inherit = 'stock.move'

    # Además de las medidas de corte de safra_mrp_cotizador (safra_cantidad_piezas = cortes,
    # safra_ancho_corte, safra_alto_corte): estampado y trazabilidad de la fórmula.
    safra_campo_id = fields.Many2one('safra.formula.field', string='Campo general', copy=False,
                                     help='Campo general de la fórmula que calculó este consumo.')
    safra_formula_id = fields.Many2one('safra.formula', string='Fórmula', copy=False, index='btree_not_null',
                                       help='Fórmula que calculó este consumo.')
    safra_formula_version = fields.Integer(string='Versión de la fórmula', copy=False, aggregator=None,
                                           help='Versión con la que se calculó. No cambia si después se edita la '
                                                'fórmula.')
    safra_ancho_estampado = fields.Float(string='Ancho de estampado (m)', digits=(12, 3), copy=False)
    safra_alto_estampado = fields.Float(string='Alto de estampado (m)', digits=(12, 3), copy=False)
    safra_nota_planta = fields.Char(string='Nota de planta', copy=False, help='Texto de la fórmula para la planta; '
                                                                               'sale en la orden de corte.')
    safra_ubicacion_id = fields.Many2one(
        'stock.location', string='Ubicación de la fórmula', copy=False,
        help='Bodega de origen que dio el catálogo de fórmulas (fórmula, campo general o sistema). Se conserva '
             'aunque cambie la ubicación de componentes de la orden.')

    @api.depends('safra_ubicacion_id')
    def _compute_location_id(self):
        super()._compute_location_id()
        for move in self:
            if move.raw_material_production_id and move.safra_ubicacion_id and not move.picked:
                move.location_id = move.safra_ubicacion_id
