# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

LINE_SYNC_FIELDS = {
    'plan_vallejo_apply', 'plan_vallejo_allocation_id', 'product_qty',
    'price_unit', 'tax_ids', 'product_id',
}


class PurchaseOrder(models.Model):
    _name = 'purchase.order'
    _inherit = ['purchase.order', 'plan.vallejo.block.mixin']

    def button_confirm(self):
        blocked = self.browse()
        for order in self.filtered(lambda o: o.state in ('draft', 'sent')):
            if not order._plan_vallejo_check_confirm():
                blocked |= order
        res = super(PurchaseOrder, self - blocked).button_confirm()
        if blocked:
            return blocked[0]._plan_vallejo_blocked_notification()
        return res

    def write(self, vals):
        res = super().write(vals)
        if 'state' in vals:
            self._plan_vallejo_resync_imports()
        return res

    def _plan_vallejo_resync_imports(self):
        imports = self.env['purchase.import'].sudo().search([
            ('purchases_ids', 'in', self.ids),
            ('state', 'in', ('draft', 'confirm')),
        ])
        imports._plan_vallejo_sync()

    def _plan_vallejo_check_confirm(self):
        """Valida el cupo con el valor de la mercancía al confirmar la orden.

        No graba movimientos: el comprometido nace cuando la orden confirmada
        se asocia a una importación. Devuelve False si queda bloqueada.
        """
        self.ensure_one()
        lines = self.order_line.filtered(lambda l: l.plan_vallejo_apply and not l.display_type)
        if not lines:
            return self._plan_vallejo_evaluate([])
        missing = lines.filtered(lambda l: not l.plan_vallejo_allocation_id)
        if missing:
            raise UserError(_(
                'Seleccione la Asignación Plan Vallejo en las líneas marcadas como '
                'Plan Vallejo: %s', ', '.join(missing.mapped('display_name'))))
        infos = []
        for alloc in lines.plan_vallejo_allocation_id:
            if alloc.state != 'active':
                raise UserError(_(
                    'La asignación Plan Vallejo "%s" no está activa.', alloc.display_name))
            alloc_lines = lines.filtered(lambda l: l.plan_vallejo_allocation_id == alloc)
            date = fields.Date.context_today(self)
            amount = sum(
                self.currency_id._convert(l.price_subtotal, alloc.currency_id, self.company_id, date)
                for l in alloc_lines)
            infos.append(alloc._plan_vallejo_info(amount))
        return self._plan_vallejo_evaluate(infos)


class PurchaseOrderLine(models.Model):
    _inherit = 'purchase.order.line'

    plan_vallejo_enabled = fields.Boolean(
        related='product_id.product_tmpl_id.plan_vallejo_enabled',
        string='Producto habilitado para Plan Vallejo')
    plan_vallejo_apply = fields.Boolean(
        string='Aplica Plan Vallejo', default=False,
        help='Indica que esta compra específica corresponde a Plan Vallejo. '
             'Solo se puede marcar si el producto está habilitado.')
    plan_vallejo_allocation_id = fields.Many2one(
        'plan.vallejo.allocation', string='Asignación Plan Vallejo',
        domain="[('state', '=', 'active')]", index='btree_not_null',
        help='Asignación inicial. La asignación definitiva se determina con la '
             'Fecha de levante de la importación.')

    @api.constrains('plan_vallejo_apply', 'product_id')
    def _check_plan_vallejo_enabled(self):
        for line in self:
            if line.plan_vallejo_apply and not line.product_id.product_tmpl_id.plan_vallejo_enabled:
                raise ValidationError(_(
                    'El producto "%s" no está habilitado para Plan Vallejo; no se puede '
                    'marcar la línea.', line.product_id.display_name))

    @api.onchange('product_id')
    def _onchange_product_plan_vallejo(self):
        if self.plan_vallejo_apply and not self.product_id.product_tmpl_id.plan_vallejo_enabled:
            self.plan_vallejo_apply = False
            self.plan_vallejo_allocation_id = False

    @api.onchange('plan_vallejo_apply')
    def _onchange_plan_vallejo_apply(self):
        if not self.plan_vallejo_apply:
            self.plan_vallejo_allocation_id = False
        elif not self.plan_vallejo_allocation_id:
            order = self.order_id
            date = (order.date_order or fields.Datetime.now()).date()
            self.plan_vallejo_allocation_id = self.env['plan.vallejo.allocation']._get_active_for_date(
                date, order.company_id or self.env.company)

    def write(self, vals):
        res = super().write(vals)
        if LINE_SYNC_FIELDS & set(vals):
            self.order_id._plan_vallejo_resync_imports()
        return res

    def unlink(self):
        self.env['plan.vallejo.detail'].sudo().search(
            [('purchase_line_id', 'in', self.ids)]).unlink()
        return super().unlink()
