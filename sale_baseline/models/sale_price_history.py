# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import SQL


class SalePriceHistory(models.Model):
    _name = 'sale.price.history'
    _description = 'Historial de precios por cliente'
    _auto = False
    _rec_name = 'move_id'
    _order = 'date desc, move_id desc, id desc'

    date = fields.Date(string="Fecha factura", readonly=True)
    move_id = fields.Many2one('account.move', string="Factura", readonly=True)
    move_type = fields.Selection(
        selection=[('out_invoice', "Factura"), ('out_refund', "Nota crédito")],
        string="Tipo", readonly=True)
    order_id = fields.Many2one('sale.order', string="Pedido de venta", readonly=True)
    partner_id = fields.Many2one('res.partner', string="Cliente", readonly=True)
    invoice_partner_id = fields.Many2one('res.partner', string="Contacto / Sucursal", readonly=True)
    user_id = fields.Many2one('res.users', string="Asesor", readonly=True)
    product_id = fields.Many2one('product.product', string="Producto", readonly=True)
    product_tmpl_id = fields.Many2one('product.template', string="Plantilla de producto", readonly=True)
    categ_id = fields.Many2one('product.category', string="Categoría de producto", readonly=True)
    default_code = fields.Char(string="Referencia", readonly=True)
    name = fields.Char(string="Descripción", readonly=True)
    quantity = fields.Float(string="Cantidad", digits='Product Unit', readonly=True)
    product_uom_id = fields.Many2one('uom.uom', string="Unidad", readonly=True)
    currency_id = fields.Many2one('res.currency', string="Moneda", readonly=True)
    price_unit = fields.Monetary(string="Precio unitario", aggregator='avg', readonly=True)
    discount = fields.Float(string="Descuento (%)", digits='Discount', aggregator='avg', readonly=True)
    price_net = fields.Monetary(
        string="Precio neto", aggregator='avg', readonly=True,
        help="Precio unitario después del descuento: subtotal de la línea / cantidad.")
    price_subtotal = fields.Monetary(string="Subtotal", readonly=True)
    company_id = fields.Many2one('res.company', string="Compañía", readonly=True)
    company_currency_id = fields.Many2one('res.currency', string="Moneda compañía", readonly=True)
    price_net_company = fields.Monetary(
        string="Precio neto (moneda compañía)", currency_field='company_currency_id',
        aggregator='avg', readonly=True,
        help="Precio neto convertido a la moneda de la compañía con la tasa de la factura.")
    seller_user_ids = fields.Many2many(
        'res.users', string="Vendedores del cliente",
        compute='_compute_seller_user_ids', search='_search_seller_user_ids',
        help="Comercial del cliente y, si está instalado el Multivendedor, sus vendedores asignados.")

    @property
    def _table_query(self):
        # Pedido: el primero de la relación línea de pedido / línea de factura
        return SQL("""
            SELECT
                aml.id AS id,
                am.invoice_date AS date,
                am.id AS move_id,
                am.move_type AS move_type,
                so.order_id AS order_id,
                am.commercial_partner_id AS partner_id,
                am.partner_id AS invoice_partner_id,
                am.invoice_user_id AS user_id,
                aml.product_id AS product_id,
                pp.product_tmpl_id AS product_tmpl_id,
                pt.categ_id AS categ_id,
                pp.default_code AS default_code,
                aml.name AS name,
                aml.quantity AS quantity,
                aml.product_uom_id AS product_uom_id,
                aml.currency_id AS currency_id,
                aml.price_unit AS price_unit,
                aml.discount AS discount,
                CASE WHEN aml.quantity <> 0 THEN aml.price_subtotal / aml.quantity
                     ELSE aml.price_unit END AS price_net,
                aml.price_subtotal AS price_subtotal,
                aml.company_id AS company_id,
                rc.currency_id AS company_currency_id,
                CASE WHEN aml.quantity <> 0
                         THEN aml.balance * CASE WHEN am.move_type = 'out_refund' THEN 1 ELSE -1 END / aml.quantity
                     WHEN aml.currency_id = rc.currency_id THEN aml.price_unit
                END AS price_net_company
            FROM account_move_line aml
            JOIN account_move am ON am.id = aml.move_id
            JOIN res_company rc ON rc.id = aml.company_id
            JOIN product_product pp ON pp.id = aml.product_id
            JOIN product_template pt ON pt.id = pp.product_tmpl_id
            LEFT JOIN LATERAL (
                SELECT sol.order_id
                  FROM sale_order_line_invoice_rel rel
                  JOIN sale_order_line sol ON sol.id = rel.order_line_id
                 WHERE rel.invoice_line_id = aml.id
                 ORDER BY rel.order_line_id
                 LIMIT 1
            ) so ON TRUE
            WHERE am.state = 'posted'
              AND am.move_type IN ('out_invoice', 'out_refund')
              AND aml.display_type = 'product'
        """)

    @api.depends('partner_id')
    def _compute_seller_user_ids(self):
        multiseller = 'assigned_seller_ids' in self.env['res.partner']._fields
        for record in self:
            sellers = record.partner_id.user_id
            if multiseller:
                sellers |= record.partner_id.assigned_seller_ids
            record.seller_user_ids = sellers

    def _search_seller_user_ids(self, operator, value):
        if operator != 'in':
            return NotImplemented
        domain = Domain('partner_id.user_id', 'in', value)
        if 'assigned_seller_ids' in self.env['res.partner']._fields:
            domain |= Domain('partner_id.assigned_seller_ids', 'in', value)
        return domain

    def _open_document(self, record, label):
        self.ensure_one()
        if not record:
            raise UserError(_("Este registro no tiene %s.", label))
        if not record.has_access('read'):
            raise UserError(_(
                "No tiene acceso a %(document)s %(name)s. Pídale a su gerente comercial o a contabilidad que la consulte.",
                document=label, name=record.sudo().display_name))
        action = record.get_formview_action()
        action.get('context', {}).pop('price_history_dialog', None)
        if self.env.context.get('price_history_dialog'):
            # Desde el pedido: se abre encima para no perder el pedido en edición
            action['target'] = 'new'
        return action

    def action_open_move(self):
        return self._open_document(self.move_id, _("la factura"))

    def action_open_order(self):
        return self._open_document(self.order_id, _("el pedido de venta"))
