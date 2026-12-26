# -*- coding: utf-8 -*-
from collections import defaultdict

from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_amount, formatLang

# Campos de la línea que inciden en el valor o el metraje del pedido
SHIPPING_CHARGE_LINE_FIELDS = {
    'product_id', 'product_uom_qty', 'product_uom_id', 'price_unit', 'discount', 'tax_ids', 'display_type',
}
# Campos de las líneas de cargo que solo puede cambiar el grupo autorizado
SHIPPING_CHARGE_PROTECTED_FIELDS = ('product_id', 'product_uom_id', 'product_uom_qty', 'price_unit', 'discount')


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    shipping_charge_type = fields.Selection(
        selection=[('shipping', "Shipping"), ('operational', "Operational Charge")],
        string="Shipping Charge",
        readonly=True,
        copy=False,
        index='btree_not_null',
    )
    shipping_charge_manual = fields.Boolean(
        string="Charge Edited Manually",
        copy=False,
        help="The price of this automatic charge was changed by an authorized user and is no longer updated.",
    )

    shipping_charge_locked = fields.Boolean(
        compute='_compute_shipping_charge_locked',
        help="Technical field: the automatic charge cannot be edited by the current user.",
    )

    _unique_shipping_charge = models.UniqueIndex(
        '(order_id, shipping_charge_type) WHERE (shipping_charge_type IS NOT NULL)',
        "An order can only have one line per shipping charge.",
    )

    @api.depends('shipping_charge_type')
    @api.depends_context('uid')
    def _compute_shipping_charge_locked(self):
        can_manage = self.env.user.has_group('sale_arthome.group_shipping_charge_manager')
        for line in self:
            line.shipping_charge_locked = bool(line.shipping_charge_type) and not can_manage

    def _is_delivery(self):
        return super()._is_delivery() or self.shipping_charge_type == 'shipping'

    def _can_be_invoiced_alone(self):
        return super()._can_be_invoiced_alone() and not self.shipping_charge_type

    def _check_line_unlink(self):
        undeletable_lines = super()._check_line_unlink()
        return undeletable_lines.filtered(lambda line: not line.shipping_charge_type or line.invoice_lines)

    def _compute_pricelist_item_id(self):
        charge_lines = self.filtered('shipping_charge_type')
        super(SaleOrderLine, self - charge_lines)._compute_pricelist_item_id()
        charge_lines.pricelist_item_id = False

    def _compute_price_unit(self):
        super(SaleOrderLine, self.filtered(lambda line: not line.shipping_charge_type))._compute_price_unit()

    @api.model_create_multi
    def create(self, vals_list):
        lines = super().create(vals_list)
        if not self._skip_shipping_charge_update():
            lines.order_id._update_shipping_charges()
        return lines

    def write(self, vals):
        if self.env.context.get('shipping_charge_system'):
            return super().write(vals)
        changes = self._get_shipping_charge_changes(vals)
        if changes:
            self._check_shipping_charge_access()
        res = super().write(vals)
        if changes:
            changed_lines = self.browse(list({line.id for line, _field, _old in changes}))
            changed_lines.with_context(shipping_charge_system=True).write({'shipping_charge_manual': True})
            self._post_shipping_charge_changes(changes)
        if SHIPPING_CHARGE_LINE_FIELDS.intersection(vals) and not self._skip_shipping_charge_update():
            self.order_id._update_shipping_charges()
        return res

    def unlink(self):
        if self.env.context.get('shipping_charge_system'):
            return super().unlink()
        charge_lines = self.filtered('shipping_charge_type')
        if charge_lines:
            self._check_shipping_charge_access()
            for line in charge_lines:
                line.order_id.with_context(skip_shipping_charge_update=True).write({
                    f'shipping_charge_skip_{line.shipping_charge_type}': True,
                })
                line.order_id.message_post(body=self.env._(
                    "Automatic charge removed manually: %(line)s (%(price)s). It will not be added again "
                    "until the shipping charges are recomputed.",
                    line=line.name,
                    price=format_amount(self.env, line.price_unit, line.currency_id),
                ))
        orders = self.order_id
        res = super().unlink()
        if not self._skip_shipping_charge_update():
            orders.exists()._update_shipping_charges()
        return res

    def _skip_shipping_charge_update(self):
        context = self.env.context
        return bool(
            context.get('shipping_charge_system')
            or context.get('shipping_charge_defer')
            or context.get('skip_shipping_charge_update')
        )

    def _check_shipping_charge_access(self):
        if not self.env.user.has_group('sale_arthome.group_shipping_charge_manager'):
            raise UserError(self.env._(
                "Only users allowed to manage shipping charges can change the price, discount, quantity "
                "or product of the automatic shipping and operational charges, or remove them."
            ))

    def _get_shipping_charge_changes(self, vals):
        fields_to_check = [fname for fname in SHIPPING_CHARGE_PROTECTED_FIELDS if fname in vals]
        if not fields_to_check:
            return []
        changes = []
        for line in self.filtered('shipping_charge_type'):
            for fname in fields_to_check:
                field = self._fields[fname]
                old_value = line[fname]
                new_value = vals[fname]
                if field.type == 'many2one':
                    changed = old_value.id != (new_value or False)
                elif fname == 'price_unit':
                    changed = line.currency_id.compare_amounts(old_value, new_value or 0.0) != 0
                else:
                    changed = field.convert_to_cache(new_value, line) != old_value
                if changed:
                    changes.append((line, fname, old_value))
        return changes

    def _format_shipping_charge_value(self, fname, value):
        self.ensure_one()
        field = self._fields[fname]
        if field.type == 'many2one':
            return value.display_name or ''
        if fname == 'price_unit':
            return format_amount(self.env, value, self.currency_id)
        return formatLang(self.env, value, digits=2)

    def _post_shipping_charge_changes(self, changes):
        by_order = defaultdict(list)
        for line, fname, old_value in changes:
            by_order[line.order_id].append((line, fname, old_value))
        for order, order_changes in by_order.items():
            body = Markup("<b>%s</b><ul>") % self.env._("Automatic charge modified manually.")
            for line, fname, old_value in order_changes:
                field = self._fields[fname]
                body += Markup("<li>%s - %s: %s → %s</li>") % (
                    line.product_id.display_name,
                    field._description_string(self.env),
                    line._format_shipping_charge_value(fname, old_value),
                    line._format_shipping_charge_value(fname, line[fname]),
                )
            body += Markup("</ul>")
            order.message_post(body=body)
