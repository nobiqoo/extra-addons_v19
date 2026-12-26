# -*- coding: utf-8 -*-
from odoo import api, fields, models
from odoo.fields import Domain
from odoo.tools import SQL


class SaleReservationReport(models.Model):
    _name = 'sale.reservation.report'
    _description = 'Informe de reservas de pedidos de venta'
    _auto = False
    _rec_name = 'order_id'
    _order = 'partner_id, order_id, id'

    order_id = fields.Many2one('sale.order', string="Pedido", readonly=True)
    date_order = fields.Datetime(string="Fecha del pedido", readonly=True)
    commitment_date = fields.Datetime(string="Fecha de entrega", readonly=True)
    partner_id = fields.Many2one('res.partner', string="Cliente", readonly=True)
    commercial_partner_id = fields.Many2one('res.partner', string="Empresa cliente", readonly=True)
    partner_shipping_id = fields.Many2one('res.partner', string="Dirección de entrega", readonly=True)
    user_id = fields.Many2one('res.users', string="Asesor", readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', string="Almacén", readonly=True)
    company_id = fields.Many2one('res.company', string="Compañía", readonly=True)
    product_id = fields.Many2one('product.product', string="Producto", readonly=True)
    default_code = fields.Char(string="Referencia", readonly=True)
    product_uom_id = fields.Many2one('uom.uom', string="Unidad", readonly=True)
    product_uom_qty = fields.Float(string="Cantidad pedida", digits='Product Unit', readonly=True)
    qty_delivered = fields.Float(string="Cantidad despachada", digits='Product Unit', readonly=True)
    qty_reserved = fields.Float(string="Cantidad reservada", digits='Product Unit', readonly=True)
    qty_pending = fields.Float(
        string="Pendiente por despachar", digits='Product Unit', readonly=True,
        help="Cantidad pedida menos la despachada.")
    qty_not_reserved = fields.Float(
        string="Pendiente sin reservar", digits='Product Unit', readonly=True,
        help="Lo que falta por despachar y todavía no tiene inventario reservado.")
    currency_id = fields.Many2one('res.currency', string="Moneda", readonly=True)
    amount_reserved = fields.Monetary(
        string="Valor reservado", readonly=True,
        help="Cantidad reservada por el precio neto de la línea del pedido (sin impuestos).")
    reserved_since = fields.Date(string="Reservado desde", readonly=True)
    days_reserved = fields.Integer(string="Días reservado", aggregator='max', readonly=True)
    reservation_reminder_date = fields.Datetime(string="Último aviso", readonly=True)
    seller_user_ids = fields.Many2many(
        'res.users', string="Vendedores del cliente",
        compute='_compute_seller_user_ids', search='_search_seller_user_ids',
        help="Comercial del cliente y, si está instalado el Multivendedor, sus vendedores asignados.")

    @api.depends('commercial_partner_id')
    def _compute_seller_user_ids(self):
        multiseller = 'assigned_seller_ids' in self.env['res.partner']._fields
        for record in self:
            sellers = record.commercial_partner_id.user_id
            if multiseller:
                sellers |= record.commercial_partner_id.assigned_seller_ids
            record.seller_user_ids = sellers

    def _search_seller_user_ids(self, operator, value):
        if operator != 'in':
            return NotImplemented
        domain = Domain('commercial_partner_id.user_id', 'in', value)
        if 'assigned_seller_ids' in self.env['res.partner']._fields:
            domain |= Domain('commercial_partner_id.assigned_seller_ids', 'in', value)
        return domain

    @property
    def _table_query(self):
        # Mismo criterio de "reservado" que el aviso (sale.order.line._get_reserved_moves):
        # alistamiento o entrega en Listo / parcialmente disponible, sin devoluciones, en la unidad de la línea
        return SQL("""
            WITH reserved AS (
                SELECT sm.sale_line_id,
                       SUM(sm.quantity * mu.factor / NULLIF(lu.factor, 0)) AS qty,
                       MIN(sml.create_date) AS since
                  FROM stock_move sm
                  JOIN sale_order_line sl ON sl.id = sm.sale_line_id
                  JOIN uom_uom mu ON mu.id = sm.product_uom
                  JOIN uom_uom lu ON lu.id = sl.product_uom_id
                  JOIN stock_picking sp ON sp.id = sm.picking_id
                  JOIN stock_picking_type spt ON spt.id = sp.picking_type_id
                  LEFT JOIN LATERAL (
                      SELECT MIN(create_date) AS create_date FROM stock_move_line WHERE move_id = sm.id
                  ) sml ON TRUE
                 WHERE sm.state IN ('assigned', 'partially_available')
                   AND spt.code IN ('outgoing', 'internal')
                   AND sm.origin_returned_move_id IS NULL
                 GROUP BY sm.sale_line_id
            )
            SELECT
                sol.id AS id,
                so.id AS order_id,
                so.date_order AS date_order,
                so.commitment_date AS commitment_date,
                so.partner_id AS partner_id,
                rp.commercial_partner_id AS commercial_partner_id,
                so.partner_shipping_id AS partner_shipping_id,
                so.user_id AS user_id,
                so.warehouse_id AS warehouse_id,
                so.company_id AS company_id,
                sol.product_id AS product_id,
                pp.default_code AS default_code,
                sol.product_uom_id AS product_uom_id,
                sol.product_uom_qty AS product_uom_qty,
                sol.qty_delivered AS qty_delivered,
                COALESCE(r.qty, 0) AS qty_reserved,
                GREATEST(sol.product_uom_qty - sol.qty_delivered, 0) AS qty_pending,
                GREATEST(sol.product_uom_qty - sol.qty_delivered - COALESCE(r.qty, 0), 0) AS qty_not_reserved,
                so.currency_id AS currency_id,
                CASE WHEN sol.product_uom_qty <> 0
                     THEN sol.price_subtotal / sol.product_uom_qty * COALESCE(r.qty, 0) ELSE 0 END AS amount_reserved,
                r.since::date AS reserved_since,
                (CURRENT_DATE - r.since::date) AS days_reserved,
                so.reservation_reminder_date AS reservation_reminder_date
            FROM sale_order_line sol
            JOIN sale_order so ON so.id = sol.order_id
            JOIN res_partner rp ON rp.id = so.partner_id
            JOIN product_product pp ON pp.id = sol.product_id
            JOIN product_template pt ON pt.id = pp.product_tmpl_id
            LEFT JOIN reserved r ON r.sale_line_id = sol.id
            WHERE so.state = 'sale'
              AND sol.display_type IS NULL
              AND pt.is_storable
              AND (r.qty > 0 OR sol.product_uom_qty > sol.qty_delivered)
        """)
