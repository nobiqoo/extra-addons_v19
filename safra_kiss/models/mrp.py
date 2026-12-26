# -*- coding: utf-8 -*-
from odoo import fields, models

ESTADOS_KISS = [('pendiente', 'Pendiente de integrar'), ('integrada', 'Integrada en KISS'),
                ('cortada', 'Corte completo'), ('no_aplica', 'No va a KISS')]


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    safra_kiss_estado = fields.Selection(ESTADOS_KISS, string='Estado KISS', copy=False, index=True, tracking=True)
    safra_kiss_fecha_integracion = fields.Datetime(string='Integrada en KISS el', copy=False, readonly=True)

    def action_confirm(self):
        res = super().action_confirm()
        for production in self.filtered(lambda p: p.safra_quote_line_id and not p.safra_kiss_estado):
            hay_corte = production.move_raw_ids.filtered(lambda m: m.safra_tipo_pieza in ('tela', 'cenefa', 'tubo', 'perfil', 'cabezal'))
            production.safra_kiss_estado = 'pendiente' if hay_corte else 'no_aplica'
        return res


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    safra_kiss_estado = fields.Selection(ESTADOS_KISS, string='Estado KISS', compute='_compute_safra_kiss_estado')

    def _compute_safra_kiss_estado(self):
        for order in self:
            estados = set(order.mrp_production_ids.mapped('safra_kiss_estado')) - {False, 'no_aplica'}
            order.safra_kiss_estado = ('pendiente' if 'pendiente' in estados else
                                       'integrada' if 'integrada' in estados else
                                       'cortada' if estados == {'cortada'} else False)
