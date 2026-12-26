# -*- coding: utf-8 -*-
import json

from odoo import fields, models


class StockLocation(models.Model):
    _inherit = 'stock.location'

    safra_codigo_sap = fields.Char(
        string='Código de bodega SAP / KISS', index=True,
        help='Código que usa KISS para esta ubicación (10001, 10004, 10013-2, 10020-4…). Con él viaja la bodega de '
             'cada pieza en OrderList (Warehouse) y lo nombran las fórmulas de LdM en su bodega de origen.')
    safra_kiss_maquina = fields.Char(
        string='Máquina KISS',
        help='Nombre de la máquina de corte en KISS, tal como lo usa KISS (p. ej. MATIC en 10013-2, VERTICAL M7 en '
             '10013-11). Al validar un traslado hacia esta ubicación, Odoo avisa a KISS que el rollo está en la '
             'máquina. Déjelo vacío si la bodega tiene varias máquinas (10013-1: ROLLER M1, ROLLER M2, KOREANA M3, '
             'M4, M6, VINTAGE M8): KISS manda la máquina al pedir el traslado.')


class StockLot(models.Model):
    _inherit = 'stock.lot'

    safra_ancho_m = fields.Float(string='Ancho (m)', digits=(12, 3))
    safra_alto_m = fields.Float(string='Alto / largo (m)', digits=(12, 3))
    safra_es_retazo = fields.Boolean(string='Retazo / sobrante')
    safra_lote_origen_id = fields.Many2one('stock.lot', string='Lote de origen', index='btree_not_null')
    safra_defecto = fields.Boolean(string='Con defecto', help='Rollo con reporte de defecto: KISS no lo usa.')


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _safra_corte_en_kiss(self):
        """Piezas de corte de una OP del cotizador: el rollo / la barra los elige KISS, Odoo no los reserva."""
        return self.filtered(lambda m: m.raw_material_production_id.safra_quote_line_id
                             and m.safra_tipo_pieza in ('tela', 'cenefa', 'tubo', 'perfil', 'cabezal'))

    def _action_assign(self, force_qty=False):
        if self.env.context.get('safra_kiss_reservar'):
            return super()._action_assign(force_qty=force_qty)
        return super(StockMove, self - self._safra_corte_en_kiss())._action_assign(force_qty=force_qty)


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    safra_kiss_request_id = fields.Char(string='Solicitud KISS', copy=False, index=True)
    safra_kiss_maquina = fields.Char(string='Máquina KISS', copy=False)
    safra_kiss_estante = fields.Char(string='Estante KISS', copy=False)

    def _action_done(self):
        res = super()._action_done()
        self._safra_avisar_rollo_en_mesa()
        return res

    def _safra_avisar_rollo_en_mesa(self):
        """Avisa a KISS (PATCH /logistics/material) por cada lote que llegó a una mesa o máquina de corte."""
        Log = self.env['safra.kiss.log'].sudo()
        if not self.env['ir.config_parameter'].sudo().get_param('safra_kiss.url'):
            return
        for picking in self.filtered(lambda p: p.picking_type_code == 'internal'):
            for ml in picking.move_line_ids.filtered(lambda l: l.lot_id and l.quantity):
                maquina = picking.safra_kiss_maquina or ml.location_dest_id.safra_kiss_maquina
                if not maquina:
                    continue
                datos = {'metodo_http': 'PATCH', 'ruta': '/logistics/material',
                         'params': {'nameOfMachine': maquina, 'batchNum': ml.lot_id.name,
                                    'shelfName': picking.safra_kiss_estante or ml.location_dest_id.name}}
                log = Log.create({'direccion': 'salida', 'metodo': 'rollo_en_mesa', 'estado': 'pendiente',
                                  'payload': json.dumps(datos), 'res_model': 'stock.picking', 'res_id': picking.id,
                                  'request_id': picking.safra_kiss_request_id})
                log._enviar_salida()
