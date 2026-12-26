# -*- coding: utf-8 -*-
from odoo import fields, models

PREFIJO = {'tela': 'TE', 'cenefa': 'CE', 'tubo': 'TU', 'perfil': 'PE', 'mecanismo': 'ME', 'soporte': 'SO',
           'terminal': 'TR', 'cabezal': 'CA', 'motor': 'MO', 'kit': 'KI'}
PIEZAS_CORTE = ('tela', 'cenefa', 'tubo', 'perfil', 'cabezal')


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    safra_quote_line_id = fields.Many2one(
        'safra.quote.line', string='Persiana (cotizador)', related='sale_line_id.safra_quote_line_id',
        store=True, index='btree_not_null')
    safra_quote_id = fields.Many2one(related='safra_quote_line_id.quote_id', string='Cotización', store=True)
    safra_ancho = fields.Float(related='safra_quote_line_id.width', string='Ancho (m)')
    safra_alto = fields.Float(related='safra_quote_line_id.height', string='Alto (m)')
    safra_sistema_id = fields.Many2one(related='safra_quote_line_id.system_id', string='Sistema')
    safra_tela_color_id = fields.Many2one(related='safra_quote_line_id.color_id', string='Tela / color')
    safra_pieza_ids = fields.One2many(
        'stock.move', 'raw_material_production_id', string='Piezas de corte',
        domain=[('safra_tipo_corte', '!=', False)])

    def _safra_operacion(self, etapa):
        self.ensure_one()
        return self.bom_id.operation_ids.filtered(lambda o: o.safra_etapa == etapa)[:1]

    def _safra_moves_raw_values(self):
        """Componentes de la persiana (cotizador) como valores de stock.move, escalados a la cantidad de la OP."""
        self.ensure_one()
        persiana = self.sale_line_id.safra_quote_line_id
        factor = (self.product_qty or 0.0) / (persiana.quantity or 1)
        vals = []
        for i, comp in enumerate(persiana._safra_componentes_produccion(), start=1):
            product = comp['product']
            operacion = self._safra_operacion(comp['etapa'])
            data = self._get_move_raw_values(product, comp['qty'] * factor, product.uom_id,
                                             operation_id=operacion.id or False)
            data.update({
                'sequence': i,
                'safra_tipo_pieza': comp['pieza'],
                'safra_tipo_corte': '%s-%s-%s-%s' % (PREFIJO.get(comp['pieza'], 'XX'), self.sale_line_id.order_id.id,
                                                     self.sale_line_id.id, i),
                'safra_corte': comp['corte'],
                'safra_ancho_corte': comp['ancho'],
                'safra_alto_corte': comp['alto'],
                'safra_anadidos': comp['anadidos'],
                'safra_cantidad_piezas': comp['piezas'],
                # Las piezas de corte las consume quien corta (KISS / Planta), no la OP al terminar.
                'manual_consumption': comp['pieza'] in PIEZAS_CORTE,
            })
            vals.append(data)
        return vals

    def _get_moves_raw_values(self):
        safra = self.filtered(lambda p: p.sale_line_id.safra_quote_line_id)
        moves = super(MrpProduction, self - safra)._get_moves_raw_values()
        for production in safra:
            # El cálculo nativo conserva los componentes sin línea de LdM: no se duplican.
            if production.move_raw_ids.filtered('safra_tipo_corte'):
                continue
            moves += production._safra_moves_raw_values()
        return moves

    def _safra_quitar_etapas_no_aplican(self):
        """Elimina las OT de costura / ensamble cuando la persiana no las lleva."""
        for production in self.filtered('safra_quote_line_id'):
            persiana = production.safra_quote_line_id
            sobran = production.workorder_ids.filtered(
                lambda wo: wo.operation_id.safra_etapa and wo.state in ('pending', 'waiting', 'ready', 'blocked')
                and not persiana._safra_lleva_etapa(wo.operation_id.safra_etapa))
            if sobran:
                production.move_raw_ids.filtered(lambda m: m.workorder_id in sobran).workorder_id = False
                sobran.unlink()

    def action_confirm(self):
        self._safra_quitar_etapas_no_aplican()
        return super().action_confirm()
