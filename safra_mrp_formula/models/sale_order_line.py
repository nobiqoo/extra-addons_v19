# -*- coding: utf-8 -*-
from odoo import api, fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    # Datos del portal que leen las fórmulas (vienen de la persiana del cotizador).
    safra_ancho = fields.Float(related='safra_quote_line_id.width', string='Ancho (m)')
    safra_alto = fields.Float(related='safra_quote_line_id.height', string='Alto (m)')
    safra_tela_id = fields.Many2one('product.product', string='Tela', compute='_compute_safra_portal')
    safra_tela2_id = fields.Many2one('product.product', string='Tela 2', compute='_compute_safra_portal')
    safra_motor_id = fields.Many2one('product.product', string='Motor', compute='_compute_safra_portal')
    safra_config_state = fields.Selection(
        [('ok', 'Componentes calculados'), ('revision', 'En revisión')], string='Configuración LdM',
        copy=False, readonly=True,
        help='Resultado de las fórmulas en la orden de fabricación de esta línea. En revisión: ingeniería debe '
             'corregir el catálogo y recalcular la orden.')
    safra_config_error = fields.Text(string='Error de configuración', copy=False, readonly=True,
                                     help='Qué fórmula falló y por qué.')

    @api.depends('safra_quote_line_id')
    def _compute_safra_portal(self):
        Engine = self.env['safra.formula.engine']
        for linea in self:
            persiana = linea.safra_quote_line_id
            linea.safra_tela_id = persiana.color_id.product_tmpl_id.product_variant_id
            linea.safra_tela2_id = persiana.color_id_2.product_tmpl_id.product_variant_id
            linea.safra_motor_id = Engine._producto_portal(persiana, 'motor') if persiana else False
