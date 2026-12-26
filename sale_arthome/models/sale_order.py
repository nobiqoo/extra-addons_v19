# -*- coding: utf-8 -*-
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare, format_amount, formatLang

PROPAGATION_FIELDS = {'carrier_partner_id', 'carrier_tracking_number', 'propagate_to_pickings'}
SHIPPING_CHARGE_ORDER_FIELDS = {
    'order_line', 'partner_id', 'pricelist_id', 'currency_id', 'date_order',
    'company_id', 'fiscal_position_id', 'payment_term_id',
}
SHIPPING_CHARGE_TYPES = ('shipping', 'operational')


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    carrier_partner_id = fields.Many2one(
        comodel_name='res.partner',
        string="Carrier",
        domain="[('is_carrier', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company_id)]",
        copy=False,
        index='btree_not_null',
        tracking=True,
    )
    carrier_tracking_number = fields.Char(string="Tracking Number", copy=False, tracking=True)
    propagate_to_pickings = fields.Boolean(
        string="Propagate to Deliveries",
        help="Copy the carrier and the tracking number to the deliveries of this order when it is confirmed and whenever they change.",
    )

    shipping_charge_length = fields.Float(
        string="Order Length (m)",
        digits='Product Unit',
        readonly=True,
        copy=False,
        help="Total length of the order lines, in meters, used by the shipping conditions.",
    )
    shipping_charge_amount_base = fields.Monetary(
        string="Considered Value",
        readonly=True,
        copy=False,
        help="Order value compared with the shipping conditions threshold, without the automatic charges.",
    )
    shipping_charge_skip_shipping = fields.Boolean(
        string="Shipping Charge Removed",
        copy=False,
        help="The shipping line was removed manually and is not added again until the charges are recomputed.",
    )
    shipping_charge_skip_operational = fields.Boolean(
        string="Operational Charge Removed",
        copy=False,
        help="The operational charge line was removed manually and is not added again until the charges are recomputed.",
    )
    shipping_charge_summary = fields.Char(
        string="Applied Charges",
        compute='_compute_shipping_charge_summary',
    )
    shipping_charge_missing_length_ids = fields.Many2many(
        comodel_name='product.product',
        string="Products without Meters per Unit",
        compute='_compute_shipping_charge_missing_length_ids',
    )

    @api.depends('order_line.shipping_charge_type', 'order_line.price_subtotal')
    def _compute_shipping_charge_summary(self):
        labels = dict(self.env['sale.order.line']._fields['shipping_charge_type']._description_selection(self.env))
        for order in self:
            charge_lines = order.order_line.filtered('shipping_charge_type')
            order.shipping_charge_summary = ", ".join(
                f"{labels[line.shipping_charge_type]} ({format_amount(self.env, line.price_subtotal, order.currency_id)})"
                for line in charge_lines
            ) or False

    @api.depends('order_line.product_id', 'order_line.product_uom_id', 'state')
    def _compute_shipping_charge_missing_length_ids(self):
        for order in self:
            if order.state == 'cancel':
                order.shipping_charge_missing_length_ids = False
                continue
            order.shipping_charge_missing_length_ids = order._get_shipping_charge_length()[2]

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.context.get('skip_shipping_charge_update'):
            return super().create(vals_list)
        orders = super(SaleOrder, self.with_context(shipping_charge_defer=True)).create(vals_list)
        orders = orders.with_env(self.env)
        orders._update_shipping_charges()
        return orders

    def write(self, vals):
        update_charges = (
            SHIPPING_CHARGE_ORDER_FIELDS.intersection(vals)
            and not self.env.context.get('skip_shipping_charge_update')
            and not self.env.context.get('shipping_charge_defer')
        )
        if update_charges:
            res = super(SaleOrder, self.with_context(shipping_charge_defer=True)).write(vals)
            self._update_shipping_charges()
        else:
            res = super().write(vals)
        if PROPAGATION_FIELDS.intersection(vals) and not self.env.context.get('skip_carrier_propagation'):
            self._propagate_carrier_to_pickings()
        return res

    def _get_copiable_order_lines(self):
        return super()._get_copiable_order_lines().filtered(lambda line: not line.shipping_charge_type)

    def _get_update_prices_lines(self):
        return super()._get_update_prices_lines().filtered(lambda line: not line.shipping_charge_type)

    def action_confirm(self):
        self.filtered(lambda order: order.state in ('draft', 'sent'))._update_shipping_charges()
        return super().action_confirm()

    def action_update_shipping_charges(self):
        invalid = self.filtered(lambda order: order.state == 'cancel' or order.invoice_status == 'invoiced')
        if invalid:
            raise UserError(_(
                "Shipping charges cannot be recomputed on cancelled or fully invoiced orders: %s",
                ", ".join(invalid.mapped('name')),
            ))
        self.with_context(skip_shipping_charge_update=True).write({
            'shipping_charge_skip_shipping': False,
            'shipping_charge_skip_operational': False,
        })
        locked_orders = self.filtered('locked')
        locked_orders.with_context(skip_shipping_charge_update=True).locked = False
        try:
            self._update_shipping_charges(force=True)
        finally:
            locked_orders.with_context(skip_shipping_charge_update=True).locked = True
        for order in self:
            order.message_post(body=_(
                "Shipping charges recomputed. Applied charges: %s",
                order.shipping_charge_summary or _("none"),
            ))
        return True

    def _get_shipping_charge_base_lines(self):
        self.ensure_one()
        return self.order_line.filtered(
            lambda line: not line.display_type and not line.shipping_charge_type and not line.is_downpayment)

    def _get_shipping_charge_value(self, config):
        """Calcula el valor del pedido sin los cargos: base más los impuestos de los grupos configurados."""
        self.ensure_one()
        AccountTax = self.env['account.tax']
        base_lines = [line._prepare_base_line_for_taxes_computation()
                      for line in self._get_shipping_charge_base_lines()]
        AccountTax._add_tax_details_in_base_lines(base_lines, self.company_id)
        AccountTax._round_base_lines_tax_details(base_lines, self.company_id)
        tax_totals = AccountTax._get_tax_totals_summary(
            base_lines=base_lines,
            currency=self.currency_id or self.company_id.currency_id,
            company=self.company_id,
        )
        value = tax_totals['base_amount_currency']
        if config.threshold_includes_tax:
            group_ids = set(config.tax_group_ids.ids)
            value += sum(
                tax_group['tax_amount_currency']
                for subtotal in tax_totals['subtotals']
                for tax_group in subtotal['tax_groups']
                if tax_group['id'] in group_ids
            )
        return value

    def _get_shipping_charge_length(self):
        self.ensure_one()
        meter = self.env.ref('uom.product_uom_meter')
        length = 0.0
        measured = False
        missing = self.env['product.product']
        for line in self._get_shipping_charge_base_lines():
            product = line.product_id
            if not product or product.type != 'consu' or not line.product_uom_qty:
                continue
            uom = line.product_uom_id or product.uom_id
            if uom._has_common_reference(meter):
                length += uom._compute_quantity(line.product_uom_qty, meter, round=False)
                measured = True
            elif product.length_per_unit:
                qty = line.product_uom_qty
                if uom != product.uom_id and uom._has_common_reference(product.uom_id):
                    qty = uom._compute_quantity(qty, product.uom_id, round=False)
                length += qty * product.length_per_unit
                measured = True
            else:
                missing |= product
        return length, measured, missing

    def _is_shipping_charge_applicable(self, config):
        """Indica si el pedido está sujeto a las condiciones de envío (vigencia, exención y líneas)."""
        self.ensure_one()
        if not config or not self.date_order:
            return False
        partner = self.partner_id.commercial_partner_id.with_company(self.company_id)
        if partner.shipping_charge_exempt:
            return False
        tz = self.user_id.tz or self.env.user.tz or 'UTC'
        order_date = fields.Datetime.context_timestamp(self.with_context(tz=tz), self.date_order).date()
        if order_date < config.date_start:
            return False
        return bool(self._get_shipping_charge_base_lines().filtered('product_id'))

    def _format_shipping_charge_length(self, length):
        text = formatLang(self.env, length, digits=2)
        decimal_point = self.env['res.lang']._get_data(code=self.env.lang or 'en_US').decimal_point
        return text.rstrip('0').rstrip(decimal_point) if decimal_point in text else text

    def _get_shipping_charge_evaluation(self, config):
        self.ensure_one()
        length, measured, _missing = self._get_shipping_charge_length()
        result = {'value': 0.0, 'length': length, 'charges': {}}
        if not config:
            return result
        currency = self.currency_id or self.company_id.currency_id
        value = self._get_shipping_charge_value(config)
        result['value'] = value
        if not self._is_shipping_charge_applicable(config):
            return result
        company_currency = config.currency_id
        order_date = self.date_order

        def convert(amount):
            return company_currency._convert(amount, currency, self.company_id, order_date)

        order = self.with_context(lang=self.partner_id.lang or self.env.lang)
        threshold = convert(config.amount_threshold)
        if (config.shipping_product_id and config.amount_threshold
                and currency.compare_amounts(value, threshold) < 0):
            label = (order.env._("taxes included") if config.threshold_includes_tax
                     else order.env._("taxes excluded"))
            result['charges']['shipping'] = {
                'product': config.shipping_product_id,
                'price_unit': convert(config.shipping_amount),
                'name': order.env._(
                    "Shipping – order under %(amount)s %(label)s",
                    amount=format_amount(order.env, threshold, currency),
                    label=label,
                ),
            }
        precision = self.env['decimal.precision'].precision_get('Product Unit')
        if (config.operational_product_id and config.length_threshold and measured
                and float_compare(length, config.length_threshold, precision_digits=precision) < 0):
            result['charges']['operational'] = {
                'product': config.operational_product_id,
                'price_unit': convert(config.operational_amount),
                'name': order.env._(
                    "Operational and logistics charge – order under %(threshold)s m (%(length)s m)",
                    threshold=order._format_shipping_charge_length(config.length_threshold),
                    length=order._format_shipping_charge_length(length),
                ),
            }
        return result

    def _update_shipping_charges(self, force=False):
        states = ('draft', 'sent', 'sale') if force else ('draft', 'sent')
        orders = self.filtered(lambda order: order.state in states and not order.locked)
        if not orders:
            return
        configs = self.env['sale.shipping.charge.config']._get_by_company(orders.company_id)
        SaleOrderLine = self.env['sale.order.line']
        lines_to_unlink = SaleOrderLine
        vals_to_create = []
        for order in orders:
            evaluation = order._get_shipping_charge_evaluation(configs.get(order.company_id))
            currency = order.currency_id or order.company_id.currency_id
            order_vals = {}
            if currency.compare_amounts(order.shipping_charge_amount_base, evaluation['value']):
                order_vals['shipping_charge_amount_base'] = evaluation['value']
            if float_compare(order.shipping_charge_length, evaluation['length'], precision_digits=4):
                order_vals['shipping_charge_length'] = evaluation['length']
            if order_vals:
                order.with_context(skip_shipping_charge_update=True).write(order_vals)
            charge_lines = order.order_line.filtered('shipping_charge_type')
            next_sequence = max(order.order_line.mapped('sequence'), default=10) + 1
            for charge_type in SHIPPING_CHARGE_TYPES:
                type_lines = charge_lines.filtered(lambda line: line.shipping_charge_type == charge_type)
                if type_lines.filtered(lambda line: line.qty_invoiced or line.invoice_lines):
                    continue
                charge = evaluation['charges'].get(charge_type)
                if not charge:
                    lines_to_unlink |= type_lines
                    continue
                if order[f'shipping_charge_skip_{charge_type}'] and not type_lines:
                    continue
                if not type_lines:
                    vals_to_create.append({
                        'order_id': order.id,
                        'product_id': charge['product'].id,
                        'product_uom_qty': 1.0,
                        'price_unit': charge['price_unit'],
                        'name': charge['name'],
                        'shipping_charge_type': charge_type,
                        'sequence': next_sequence,
                    })
                    next_sequence += 1
                    continue
                line = type_lines[:1]
                lines_to_unlink |= type_lines[1:]
                line_vals = {}
                if line.name != charge['name']:
                    line_vals['name'] = charge['name']
                if not line.shipping_charge_manual and (
                        line.product_id != charge['product']
                        or currency.compare_amounts(line.price_unit, charge['price_unit'])):
                    line_vals.update(product_id=charge['product'].id, price_unit=charge['price_unit'])
                if line_vals:
                    line.with_context(shipping_charge_system=True).write(line_vals)
        if lines_to_unlink:
            lines_to_unlink.with_context(shipping_charge_system=True).unlink()
        if vals_to_create:
            SaleOrderLine.with_context(shipping_charge_system=True).create(vals_to_create)

    def _action_confirm(self):
        res = super()._action_confirm()
        self._propagate_carrier_to_pickings()
        return res

    def _propagate_carrier_to_pickings(self):
        orders = self.filtered('propagate_to_pickings').sudo()
        pickings_by_values = defaultdict(lambda: self.env['stock.picking'])
        for order in orders:
            values = (order.carrier_partner_id.id, order.carrier_tracking_number)
            pickings_by_values[values] |= order.picking_ids.filtered(
                lambda picking: picking.state != 'cancel'
                and (picking.carrier_partner_id.id, picking.carrier_tracking_number) != values
            )
        for (carrier_id, tracking_number), pickings in pickings_by_values.items():
            if not pickings:
                continue
            pickings.with_context(skip_carrier_sync=True).write({
                'carrier_partner_id': carrier_id,
                'carrier_tracking_number': tracking_number,
            })
            for picking in pickings:
                picking.message_post(body=_("Transportadora y guía tomadas del pedido %s.", picking.sale_id.name))

    def action_open_shipping_report(self):
        """Abre el reporte de información de guías filtrado por los pedidos seleccionados."""
        action = self.env['ir.actions.act_window']._for_xml_id('sale_arthome.action_sale_shipping_report')
        action['domain'] = [('order_id', 'in', self.ids)]
        action['context'] = {}
        return action
