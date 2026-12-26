# -*- coding: utf-8 -*-

from odoo import models, fields, _
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    x_move_line_ids = fields.One2many(
        'stock.move.line',
        'picking_id',
        string='Línea de operación',
    )
    purchase_import_advanced = fields.Boolean(related='company_id.purchase_import_advanced')

    def _get_open_imports(self):
        """Importaciones confirmadas o parciales a las que pertenecen las recepciones."""
        purchase_orders = self.filtered(
            lambda p: p.picking_type_code == 'incoming'
        ).purchase_id
        imports = self.env['purchase.import']
        if purchase_orders:
            imports |= self.env['purchase.import'].search([
                ('purchases_ids', 'in', purchase_orders.ids)
            ])
        imports |= self.env['purchase.import'].search([
            ('pickings_ids', 'in', self.ids)
        ])
        return imports.filtered(lambda r: r.state in ('confirm', 'partial'))

    def button_validate(self):
        picking_flow = self.filtered(
            lambda p: p.company_id._purchase_import_flow() == 'picking'
        )
        if picking_flow and picking_flow != self:
            raise UserError(_(
                "Valide por separado las recepciones de compañías con distinto flujo de "
                "validación de importaciones."
            ))
        if picking_flow:
            # Flujo por recepción: se valida desde Inventario/Compras y la importación
            # conserva el backorder; solo se cierra al recibir el 100 %.
            imports = self._get_open_imports()
            res = super(StockPicking, self.with_context(from_import=True)).button_validate()
            if res is True:
                imports._update_receipt_state()
            return res

        if self.env.context.get('from_import'):
            return self._button_validate_from_import()

        for picking in self.filtered(lambda s: s.picking_type_code == 'incoming'):
            purchase_order = picking.purchase_id

            if purchase_order:
                import_orders = self.env['purchase.import'].search([
                    ('purchases_ids', 'in', purchase_order.ids)
                ])

                if import_orders:
                    import_info = "\n".join([
                        f"- Orden(es) de Compra: {purchase_order.name} - Importación: {imp.name}"
                        for imp in import_orders
                    ])
                    error_message = _(
                        """No se puede validar la orden de compra, debido a que está relacionado con una importación. Por favor, realice la validación a partir de la importación: {}""").format(import_info)
                    raise UserError(error_message)
        return self._button_validate_from_import()

    def _button_validate_from_import(self):
        res = super(StockPicking, self).button_validate()

        if res is True and self.env.context.get('purchase_import_id'):
            Purchase = self.env['purchase.import']
            purchase_import_id = self.env.context.get('purchase_import_id')
            purchase_import = Purchase.browse(purchase_import_id)
            purchase_import.action_done()

        return res
