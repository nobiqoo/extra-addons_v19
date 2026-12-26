# -*- coding: utf-8 -*-

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = 'purchase.order'

    has_subcontracted_lines = fields.Boolean(
        string='Has Subcontracted Lines',
        compute='_compute_has_subcontracted_lines',
    )

    @api.depends('order_line.is_subcontracted')
    def _compute_has_subcontracted_lines(self):
        """Indica si la orden tiene líneas de productos de subcontratación."""
        for order in self:
            order.has_subcontracted_lines = any(order.order_line.mapped('is_subcontracted'))

    def button_approve(self, force=False):
        self._check_production_measures()
        return super().button_approve(force=force)

    def _check_production_measures(self):
        """Bloquea la confirmación si una línea de subcontratación no tiene Ancho o Alto."""
        orders = self.filtered(lambda order: order.state not in ('purchase', 'cancel'))
        missing_lines = orders.order_line.filtered(
            lambda line: line.is_subcontracted and (not line.width or not line.height)
        )
        if missing_lines:
            raise UserError(_(
                "Width and Height are required on subcontracted products before confirming the order:\n%s",
                '\n'.join('- %s: %s' % (line.order_id.name, line.product_id.display_name) for line in missing_lines),
            ))

    def action_send_production_order(self):
        """Abre el asistente de correo con la plantilla de la Orden de Producción."""
        self.ensure_one()
        template = self.env.ref('purchase_report_arthome.email_template_production_order', raise_if_not_found=False)
        compose_form = self.env.ref('mail.email_compose_message_wizard_form', raise_if_not_found=False)
        ctx = {
            'default_model': 'purchase.order',
            'default_res_ids': self.ids,
            'default_template_id': template.id if template else False,
            'default_composition_mode': 'comment',
            'default_email_layout_xmlid': 'mail.mail_notification_layout_with_responsible_signature',
            'email_notification_allow_footer': True,
            'force_email': True,
            'hide_mail_template_management_options': True,
            'model_description': _('Production Order'),
        }
        return {
            'name': _('Compose Email'),
            'type': 'ir.actions.act_window',
            'view_mode': 'form',
            'res_model': 'mail.compose.message',
            'views': [(compose_form.id if compose_form else False, 'form')],
            'target': 'new',
            'context': ctx,
        }

    def _get_production_order_customer(self):
        self.ensure_one()
        sale_orders = self.sudo()._get_sale_orders()
        if not sale_orders:
            return {'name': self.company_id.name, 'order': '', 'code': ''}
        return {
            'name': ', '.join(sale_orders.partner_id.mapped('name')),
            'order': ', '.join(sale_orders.mapped('name')),
            'code': ', '.join(ref for ref in sale_orders.mapped('client_order_ref') if ref),
        }

    def _get_production_order_lines(self):
        """Arma el detalle por línea, el resumen por insumo y el total de metros de la Orden de Producción."""
        self.ensure_one()
        meter = self.env.ref('uom.product_uom_meter', raise_if_not_found=False)
        order_lines = self.order_line.filtered(lambda line: not line.display_type)
        bom_by_line = order_lines._get_subcontract_bom_by_line()
        rows = []
        summary = {}
        total_meters = 0.0
        for line in order_lines:
            components = []
            bom = bom_by_line.get(line)
            if bom:
                factor = line.product_uom_id._compute_quantity(line.product_qty, bom.product_uom_id, round=False) / bom.product_qty
                _boms, exploded_lines = bom.explode(line.product_id, factor, picking_type=bom.picking_type_id)
                for bom_line, line_data in exploded_lines:
                    if bom_line.child_bom_id and bom_line.child_bom_id.type == 'phantom' or bom_line.product_id.type != 'consu':
                        continue
                    component = bom_line.product_id
                    quantity = bom_line.product_uom_id._compute_quantity(line_data['qty'], component.uom_id, round=False)
                    is_meter = component.uom_id == meter
                    components.append({
                        'product': component,
                        'quantity': quantity,
                        'uom': component.uom_id,
                        'is_meter': is_meter,
                    })
                    total = summary.setdefault(component, {'product': component, 'quantity': 0.0, 'uom': component.uom_id, 'is_meter': is_meter})
                    total['quantity'] += quantity
                    if is_meter:
                        total_meters += quantity
            rows.append({'line': line, 'components': components})
        return {
            'rows': rows,
            'summary': list(summary.values()),
            'total_meters': total_meters,
        }
