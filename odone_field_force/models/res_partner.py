# -*- coding: utf-8 -*-
from odoo import api, fields, models

from .ff_tools import get_param


class ResPartner(models.Model):
    _inherit = 'res.partner'

    ff_is_pos = fields.Boolean(
        string='Es punto de venta', tracking=True,
        help="Sucursal del cliente o punto propio que visita la fuerza de campo.")
    ff_own_point = fields.Boolean(
        string='Punto propio',
        help="Punto físico de la compañía. Sus agotados no generan pedido de venta al cliente.")
    ff_radius_m = fields.Integer(
        string='Radio de geocerca (m)', default=lambda self: get_param(self.env, 'default_radius_m'),
        tracking=True,
        help="Distancia máxima al punto planeado para considerar que el registro se hizo en el punto.")
    ff_portfolio_product_ids = fields.Many2many(
        'product.product', 'ff_partner_portfolio_rel', 'partner_id', 'product_id',
        string='Portafolio en la app',
        help="Productos que la app ofrece al registrar agotados en los puntos de este cliente. "
             "Vacío: todos los productos que se pueden vender.")
    ff_visit_ids = fields.One2many('ff.visit', 'partner_id', string='Visitas de campo')
    ff_visit_count = fields.Integer(string='Cantidad de visitas', compute='_compute_ff_visit_count')
    ff_has_location = fields.Boolean(
        string='Tiene ubicación', compute='_compute_ff_has_location', store=True)

    @api.depends('ff_visit_ids')
    def _compute_ff_visit_count(self):
        data = self.env['ff.visit']._read_group(
            [('partner_id', 'in', self.ids)], ['partner_id'], ['__count'])
        counts = {partner.id: count for partner, count in data}
        for partner in self:
            partner.ff_visit_count = counts.get(partner.id, 0)

    @api.depends('partner_latitude', 'partner_longitude')
    def _compute_ff_has_location(self):
        for partner in self:
            partner.ff_has_location = bool(partner.partner_latitude or partner.partner_longitude)

    def _ff_executive(self):
        """Ejecutivo comercial del punto: su vendedor o el del cliente al que pertenece."""
        self.ensure_one()
        return self.user_id or self.commercial_partner_id.user_id

    def _ff_portfolio(self):
        """Portafolio del punto (el propio o el del cliente). Vacío significa «todos»."""
        self.ensure_one()
        return self.ff_portfolio_product_ids or self.commercial_partner_id.ff_portfolio_product_ids

    def action_ff_view_visits(self):
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('odone_field_force.action_ff_visit')
        action['domain'] = [('partner_id', '=', self.id)]
        action['context'] = {'default_partner_id': self.id}
        return action
