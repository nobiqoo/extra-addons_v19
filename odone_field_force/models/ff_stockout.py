# -*- coding: utf-8 -*-
import logging
from collections import OrderedDict

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

STOCKOUT_KINDS = [
    ('total', 'Agotado total'),
    ('low', 'Bajo inventario'),
    ('excess', 'Sobreinventario'),
]


class FfStockout(models.Model):
    _name = 'ff.stockout'
    _description = 'Agotado reportado en la visita'
    _order = 'id desc'

    visit_id = fields.Many2one('ff.visit', string='Visita', required=True, ondelete='cascade', index=True)
    partner_id = fields.Many2one(related='visit_id.partner_id', string='Punto de venta', store=True)
    customer_id = fields.Many2one(related='visit_id.customer_id', string='Cliente', store=True)
    field_user_id = fields.Many2one(related='visit_id.field_user_id', string='Reportado por', store=True)
    date = fields.Date(related='visit_id.planned_date', string='Fecha', store=True)
    product_id = fields.Many2one('product.product', string='Producto', required=True, ondelete='restrict')
    kind = fields.Selection(STOCKOUT_KINDS, string='Tipo', required=True, default='total')
    qty_to_order = fields.Float(string='Cantidad a pedir', digits='Product Unit')
    note = fields.Char(string='Observación')
    replenishment_id = fields.Many2one('ff.replenishment', string='Orden de surtido', ondelete='set null')


class FfReplenishment(models.Model):
    _name = 'ff.replenishment'
    _description = 'Orden de surtido'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'id desc'

    name = fields.Char(string='Orden de surtido', required=True, copy=False, default=lambda self: _('Nuevo'))
    partner_id = fields.Many2one('res.partner', string='Punto de venta', required=True, ondelete='restrict')
    customer_id = fields.Many2one(related='partner_id.commercial_partner_id', string='Cliente', store=True)
    visit_id = fields.Many2one('ff.visit', string='Visita', ondelete='set null')
    field_user_id = fields.Many2one('ff.field.user', string='Reportada por', ondelete='set null')
    executive_id = fields.Many2one('res.users', string='Responsable', tracking=True)
    no_executive = fields.Boolean(
        string='Sin ejecutivo asignado', readonly=True,
        help="El punto no tiene ejecutivo comercial y la orden quedó a cargo del responsable de Mercadeo.")
    own_point = fields.Boolean(string='Punto propio', readonly=True)
    stockout_ids = fields.One2many('ff.stockout', 'replenishment_id', string='Agotados')
    sale_order_id = fields.Many2one('sale.order', string='Pedido sugerido', copy=False, ondelete='set null')
    state = fields.Selection([
        ('new', 'Nueva'),
        ('order_confirmed', 'Pedido confirmado'),
        ('discarded', 'Descartada'),
        ('replenished', 'Surtida'),
    ], string='Estado', default='new', required=True, tracking=True)
    cancel_reason_id = fields.Many2one(
        'ff.reason', string='Motivo de descarte', domain="[('kind', '=', 'discard')]", tracking=True)
    closed_date = fields.Datetime(string='Atendida el', readonly=True, copy=False)
    company_id = fields.Many2one(
        'res.company', string='Compañía', required=True, default=lambda self: self.env.company)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get('name') or vals['name'] == _('Nuevo'):
                vals['name'] = self.env['ir.sequence'].next_by_code('ff.replenishment') or _('Nuevo')
        return super().create(vals_list)

    def write(self, vals):
        if vals.get('state') in ('order_confirmed', 'discarded') and 'closed_date' not in vals:
            vals = dict(vals, closed_date=fields.Datetime.now())
        return super().write(vals)

    # ------------------------------------------------------------------
    # Generación desde la visita
    # ------------------------------------------------------------------
    @api.model
    def _generate_for_visit(self, visit):
        """Crea la orden de surtido y el pedido sugerido con los agotados pendientes de la visita."""
        lines = visit.stockout_ids.filtered(
            lambda s: s.kind in ('total', 'low') and not s.replenishment_id and s.qty_to_order > 0)
        if not lines:
            return self.browse()
        partner = visit.partner_id
        company = visit.company_id
        executive = partner._ff_executive()
        responsible = executive or company.ff_marketing_user_id
        replenishment = self.create({
            'partner_id': partner.id,
            'visit_id': visit.id,
            'field_user_id': visit.field_user_id.id,
            'executive_id': responsible.id,
            'no_executive': not executive,
            'own_point': partner.ff_own_point,
            'company_id': company.id,
        })
        lines.write({'replenishment_id': replenishment.id})

        if not partner.ff_own_point:
            quantities = OrderedDict()
            for line in lines:
                quantities[line.product_id.id] = quantities.get(line.product_id.id, 0.0) + line.qty_to_order
            order = self.env['sale.order'].with_company(company).create({
                'partner_id': partner.commercial_partner_id.id,
                'partner_shipping_id': partner.id,
                'user_id': responsible.id,
                'company_id': company.id,
                'origin': replenishment.name,
                'ff_origin': 'replenishment',
                'ff_visit_id': visit.id,
                'ff_replenishment_id': replenishment.id,
                'order_line': [
                    (0, 0, {'product_id': product_id, 'product_uom_qty': qty})
                    for product_id, qty in quantities.items()
                ],
            })
            replenishment.sale_order_id = order.id
        replenishment._notify_responsible()
        return replenishment

    def _notify_responsible(self):
        """Deja la actividad al responsable. Nunca debe impedir que la visita se sincronice."""
        for replenishment in self:
            responsible = replenishment.executive_id
            if not responsible:
                replenishment.message_post(body=_(
                    "El punto no tiene ejecutivo comercial ni hay responsable de Mercadeo configurado: "
                    "la orden quedó sin responsable."))
                continue
            summary = _("Agotados en %s", replenishment.partner_id.display_name)
            products = ', '.join('%s (%g)' % (line.product_id.display_name, line.qty_to_order)
                                 for line in replenishment.stockout_ids[:15])
            note = _("%(user)s reportó agotados: %(products)s",
                     user=replenishment.field_user_id.name or '', products=products)
            # La actividad va en el pedido sugerido, que es donde el ejecutivo la atiende.
            target = replenishment.sale_order_id or replenishment
            try:
                with self.env.cr.savepoint():
                    target.activity_schedule(
                        'mail.mail_activity_data_todo', user_id=responsible.id, summary=summary, note=note)
            except Exception:  # noqa: BLE001 - la alerta no puede tumbar la sincronización
                _logger.warning("No se pudo crear la actividad de la orden de surtido %s",
                                replenishment.name, exc_info=True)
                replenishment.message_post(body=_(
                    "No se pudo crear la actividad para %s. Revise sus permisos.", responsible.name))

    # ------------------------------------------------------------------
    # Acciones
    # ------------------------------------------------------------------
    def action_discard(self):
        for replenishment in self:
            if replenishment.state != 'new':
                raise UserError(_("Solo se puede descartar una orden de surtido nueva."))
            if not replenishment.cancel_reason_id:
                raise UserError(_("Indique el motivo de descarte antes de descartar la orden."))
            order = replenishment.sale_order_id
            if order and order.state in ('draft', 'sent'):
                order.with_context(ff_skip_replenishment=True)._action_cancel()
            replenishment.state = 'discarded'
        return True

    def action_mark_replenished(self):
        self.filtered(lambda r: r.state in ('new', 'order_confirmed')).write({'state': 'replenished'})
        return True

    def action_view_sale_order(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'sale.order',
            'res_id': self.sale_order_id.id,
            'view_mode': 'form',
        }
