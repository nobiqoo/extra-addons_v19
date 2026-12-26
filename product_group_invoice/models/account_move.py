# -*- coding: utf-8 -*-

from odoo import fields, models


class AccountMove(models.Model):
    _inherit = 'account.move'

    group_invoice = fields.Boolean(
        string='Agrupar factura (PDF)',
        help='Si está activo, podrás definir agrupaciones para esta factura y el PDF se '
             'imprimirá agrupado. No afecta las líneas de la factura ni la contabilidad.',
    )
    quantity_invoice_group = fields.Integer(
        string='Cantidad producto agrupado',
    )
    group_map_ids = fields.One2many(
        comodel_name='account.move.group.map',
        inverse_name='move_id',
        string='Mapeos de Agrupación (PDF)',
    )
    group_name_ids = fields.One2many(
        comodel_name='account.move.group.name',
        inverse_name='move_id',
        string='Etiquetas de agrupación (PDF)',
    )

    def action_open_group_wizard(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'res_model': 'account.move.group.wizard',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_move_id': self.id},
            'name': 'Agrupar factura (PDF)',
        }

    def get_grouped_lines(self):
        """Líneas a imprimir en el PDF, consolidadas según el mapeo de agrupación.

        Las líneas agrupadas son registros en memoria (`new()`), nunca persistidos: la
        factura, sus asientos y el XML de la DIAN siguen usando `invoice_line_ids`.
        """
        self.ensure_one()
        product_lines = self.invoice_line_ids.filtered(
            lambda line: line.display_type == 'product' and line.product_id
        )
        if not self.group_invoice or not self.group_map_ids:
            return product_lines

        map_by_line = {
            m.line_id.id: m.replace_product_id
            for m in self.group_map_ids if m.line_id in product_lines
        }
        qty_by_product = {r.product_id.id: r.quantity or 1.0 for r in self.group_name_ids}

        # dict preserva el orden de inserción, por lo que el resultado respeta el orden
        # de aparición original de las líneas.
        line_dict = {}
        for line in product_lines:
            replace_product = map_by_line.get(line.id)
            if not replace_product:
                line_dict['non_grouped_%s' % line.id] = line
                continue

            key = replace_product.id
            quantity = qty_by_product.get(replace_product.id, 1.0)
            if key not in line_dict:
                override = self.group_name_ids.filtered(
                    lambda r: r.product_id.id == replace_product.id
                )[:1]
                override_name = (
                    override.name
                    or replace_product.get_product_multiline_description_sale()
                    or replace_product.display_name
                )
                line_dict[key] = dict(line.copy_data()[0], **{
                    'product_id': replace_product.id,
                    'name': override_name,
                    'quantity': quantity,
                    'price_unit': 0.0,
                    'price_subtotal': 0.0,
                    'price_total': 0.0,
                    'discount': 0.0,
                    'product_uom_id': replace_product.uom_id.id or line.product_uom_id.id,
                })

            # price_unit se deriva del subtotal para que cantidad * precio == subtotal.
            line_dict[key]['price_unit'] += line.price_subtotal / quantity
            line_dict[key]['price_subtotal'] += line.price_subtotal
            line_dict[key]['price_total'] += line.price_total

        return [
            self.env['account.move.line'].new(val) if isinstance(val, dict) else val
            for val in line_dict.values()
        ]

    def _get_move_lines_to_report(self):
        """Hook del reporte estándar de Odoo (`account.report_invoice_document`).

        Al agrupar se devuelven las líneas consolidadas; en caso contrario se conserva
        el comportamiento estándar (secciones, subsecciones, notas y colapsos).
        """
        if self.group_invoice and self.group_map_ids:
            return self.get_grouped_lines()
        return super()._get_move_lines_to_report()


class AccountMoveGroupMap(models.Model):
    _name = 'account.move.group.map'
    _description = 'Mapeo de agrupación por factura (PDF)'
    _rec_name = 'move_id'

    move_id = fields.Many2one(
        comodel_name='account.move',
        required=True,
        ondelete='cascade',
    )
    line_id = fields.Many2one(
        comodel_name='account.move.line',
        string='Línea original',
        domain="[('move_id', '=', move_id), ('display_type', '=', 'product')]",
        required=True,
        ondelete='cascade',
    )
    replace_product_id = fields.Many2one(
        comodel_name='product.product',
        string='Producto agrupado (reemplazo)',
    )

    _uniq_move_line = models.Constraint(
        'unique(move_id, line_id)',
        'Cada línea solo puede tener un mapeo en esta factura.',
    )


class AccountMoveGroupName(models.Model):
    _name = 'account.move.group.name'
    _description = 'Etiqueta agrupación por producto y factura (PDF)'
    _rec_name = 'product_id'

    move_id = fields.Many2one(
        comodel_name='account.move',
        required=True,
        ondelete='cascade',
    )
    product_id = fields.Many2one(
        comodel_name='product.product',
        required=True,
    )
    name = fields.Text(
        string='Etiqueta (nombre a mostrar en PDF)',
    )
    quantity = fields.Float(
        string='Cantidad agrupada',
        default=1.0,
    )

    _uniq_move_product = models.Constraint(
        'unique(move_id, product_id)',
        'Ya existe una etiqueta para ese producto en esta factura.',
    )
