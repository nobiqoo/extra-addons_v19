# -*- coding: utf-8 -*-

from collections import defaultdict

from odoo import Command, _, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

# Campos del lote de origen que se copian al lote generado (solo si existen, p. ej. con product_expiry).
LOT_COPY_FIELDS = ('expiration_date', 'use_date', 'alert_date', 'removal_date', 'ref')


class MrpProduction(models.Model):
    _inherit = 'mrp.production'

    is_lot_conversion = fields.Boolean(
        string='Lot Conversion', related='bom_id.is_lot_conversion',
        help='The lots of the finished product are generated automatically from the lots consumed.')

    # ------------------------------------------------------------------
    # Lotes del producto final
    # ------------------------------------------------------------------
    def _get_or_create_conversion_lot_arthome(self, origin_lot):
        """Lote del producto final para un lote consumido: lo busca por nombre o lo crea heredando sus datos."""
        self.ensure_one()
        Lot = self.env['stock.lot']
        name = self.bom_id._get_conversion_lot_name(origin_lot.name)
        lot = Lot.search([
            ('product_id', '=', self.product_id.id),
            ('company_id', '=', self.company_id.id),
            ('name', '=', name),
        ], limit=1)
        if lot:
            if not lot.origin_lot_id:
                lot.origin_lot_id = origin_lot
            return lot
        vals = {
            'name': name,
            'product_id': self.product_id.id,
            'company_id': self.company_id.id,
            'origin_lot_id': origin_lot.id,
        }
        for field_name in LOT_COPY_FIELDS:
            if field_name in Lot._fields and origin_lot[field_name]:
                vals[field_name] = origin_lot[field_name]
        return Lot.create(vals)

    def _set_conversion_producing_lot_arthome(self):
        """Asigna el lote del primer lote consumido como lote a producir.

        El core exige un lote en la orden (y solo permite uno en productos por lote) para poder
        validarla; las líneas definitivas, una por lote consumido, se generan luego en _cal_price.
        """
        self.ensure_one()
        lines = self.move_raw_ids.filtered(lambda m: m.state != 'cancel').move_line_ids.filtered('lot_id')
        lines = lines.filtered('picked') or lines
        if not lines:
            component = self.bom_id._get_conversion_component_line().product_id
            raise UserError(_(
                'Reserve or select the lots of the component %(component)s to consume before producing '
                'this conversion order.', component=component.display_name or _('(none)')))
        origin_lot = lines.sorted('id')[:1].lot_id
        self.lot_producing_ids = [Command.set(self._get_or_create_conversion_lot_arthome(origin_lot).ids)]

    def pre_button_mark_done(self):
        for production in self.filtered(lambda p: p.is_lot_conversion and not p.lot_producing_ids):
            production._set_conversion_producing_lot_arthome()
        return super().pre_button_mark_done()

    def action_cancel(self):
        # Si se cancela una orden que ya tenía el lote provisional, no debe quedar un lote sin uso.
        placeholder_lots = self.filtered('is_lot_conversion').lot_producing_ids
        res = super().action_cancel()
        placeholder_lots.sudo()._unlink_unused_conversion_lot_arthome()
        return res

    # ------------------------------------------------------------------
    # Líneas y costo del producto final
    # ------------------------------------------------------------------
    def _cal_price(self, consumed_moves):
        res = super()._cal_price(consumed_moves)
        for production in self.filtered('is_lot_conversion'):
            production._set_conversion_finished_lines_arthome(
                consumed_moves.filtered(lambda m: m.raw_material_production_id == production))
        return res

    def _get_conversion_consumption_arthome(self, consumed_moves):
        """Cantidad (UdM del producto) y valor consumidos por lote: ({lote: cantidad}, {lote: valor})."""
        self.ensure_one()
        component = self.bom_id._get_conversion_component_line().product_id
        if not component:
            raise UserError(_('The bill of materials of %s is not a valid lot conversion BoM.', self.display_name))
        if consumed_moves.filtered(lambda m: m.product_id != component):
            raise UserError(_(
                'A lot conversion order can only consume the component %(component)s.',
                component=component.display_name))
        qty_by_lot, value_by_lot = defaultdict(float), defaultdict(float)
        for move in consumed_moves:
            move_qty = sum(move.move_line_ids.mapped('quantity_product_uom'))
            for line in move.move_line_ids:
                if not line.lot_id:
                    raise UserError(_(
                        'Every line of the component %(component)s needs a lot to convert it.',
                        component=component.display_name))
                qty = line.quantity_product_uom
                qty_by_lot[line.lot_id] += qty
                if component.lot_valuated:
                    value_by_lot[line.lot_id] += line.lot_id.standard_price * qty
                elif move_qty:
                    value_by_lot[line.lot_id] += move.value * qty / move_qty
        if not qty_by_lot:
            raise UserError(_('Nothing was consumed from the component %(component)s.', component=component.display_name))
        return qty_by_lot, value_by_lot

    def _set_conversion_finished_lines_arthome(self, consumed_moves):
        """Crea las líneas del producto final: una por lote consumido, con su cantidad y costo."""
        self.ensure_one()
        uom = self.product_id.uom_id
        move = self.move_finished_ids.filtered(
            lambda m: m.product_id == self.product_id and m.state not in ('done', 'cancel'))
        if len(move) != 1:
            raise UserError(_('The lot conversion order %s must have exactly one finished product move.', self.display_name))
        qty_by_lot, value_by_lot = self._get_conversion_consumption_arthome(consumed_moves)
        factor = self.bom_id.conversion_factor
        total_consumed = sum(qty_by_lot.values())
        produced = move.product_uom._compute_quantity(move.quantity, uom)
        expected = total_consumed * factor
        # La tolerancia absorbe el redondeo de la cantidad de cada lote.
        if abs(produced - expected) > uom.rounding * len(qty_by_lot) + 1e-9:
            raise UserError(_(
                'The quantity to produce of %(product)s (%(produced).4f %(uom)s) does not match the quantity '
                'consumed by lot times the conversion factor (%(consumed).4f x %(factor).6f = %(expected).4f %(uom)s). '
                'Adjust the quantity produced or the quantities consumed.',
                product=self.product_id.display_name, produced=produced, uom=uom.name,
                consumed=total_consumed, factor=factor, expected=expected))

        # Costo total de la orden (componentes + operaciones) calculado por el core; lo no atribuible
        # a los lotes consumidos (operaciones, costos extra) se reparte por cantidad.
        extra_value = move.price_unit * produced - sum(value_by_lot.values())
        plan = []
        for origin_lot, qty in qty_by_lot.items():
            qty_finished = uom.round(qty * factor)
            if uom.is_zero(qty_finished):
                continue
            lot_value = value_by_lot[origin_lot] + extra_value * qty / total_consumed
            plan.append((self._get_or_create_conversion_lot_arthome(origin_lot), qty_finished, lot_value / qty_finished))

        if not plan:
            raise UserError(_('The quantity consumed is too small to generate any lot of %s.', self.product_id.display_name))

        lot_valuated = self.product_id.lot_valuated and self.product_id.cost_method in ('fifo', 'average')
        price_digits = self.env['decimal.precision'].precision_get('Product Price')
        costs_differ = lot_valuated and any(
            float_compare(unit_cost, plan[0][2], precision_digits=price_digits) != 0 for _lot, _qty, unit_cost in plan)

        old_lines = move.move_line_ids
        dest_location = old_lines[:1].location_dest_id or move.location_dest_id
        old_lines.unlink()
        placeholder_lot = self.lot_producing_ids
        if not costs_differ:
            self._create_conversion_finished_lines_arthome(move, plan, dest_location)
        else:
            first_lot, first_qty, first_cost = plan[0]
            for lot, qty, unit_cost in plan[1:]:
                new_move = self.env['stock.move'].create(self._get_move_finished_values(
                    self.product_id.id, uom._compute_quantity(qty, move.product_uom), move.product_uom.id))
                new_move._action_confirm(merge=False)
                # Al confirmarse, el core le crea una línea automática con el lote provisional.
                new_move.move_line_ids.unlink()
                new_move.price_unit = unit_cost
                self._create_conversion_finished_lines_arthome(new_move, [(lot, qty, unit_cost)], dest_location)
            move.with_context(do_not_unreserve=True).product_uom_qty = uom._compute_quantity(first_qty, move.product_uom)
            move.price_unit = first_cost
            self._create_conversion_finished_lines_arthome(move, [(first_lot, first_qty, first_cost)], dest_location)

        # El lote provisional (el del primer lote consumido) puede no haberse consumido al final.
        final_lots = self.env['stock.lot'].concat(*[lot for lot, _qty, _cost in plan])
        if placeholder_lot not in final_lots:
            self.lot_producing_ids = [Command.set(final_lots[:1].ids)]
            placeholder_lot.sudo()._unlink_unused_conversion_lot_arthome()

    def _post_inventory(self, cancel_backorder=False):
        res = super()._post_inventory(cancel_backorder=cancel_backorder)
        for production in self.filtered('is_lot_conversion'):
            production._link_conversion_consumed_lines_arthome()
        return res

    def _link_conversion_consumed_lines_arthome(self):
        """Liga cada lote producido solo con las líneas consumidas de su lote de origen.

        El core liga cada línea producida con todas las consumidas, y al desfabricar un lote
        devolvería todos los componentes al primer lote consumido.
        """
        self.ensure_one()
        consumed_lines = self.move_raw_ids.filtered(lambda m: m.state == 'done').move_line_ids.filtered('lot_id')
        finished_moves = self.move_finished_ids.filtered(
            lambda m: m.state == 'done' and m.product_id == self.product_id)
        for line in finished_moves.move_line_ids.filtered('lot_id'):
            origin_lines = consumed_lines.filtered(
                lambda ml: self.bom_id._get_conversion_lot_name(ml.lot_id.name) == line.lot_id.name)
            line.consume_line_ids = [Command.set(origin_lines.ids)]

    def _create_conversion_finished_lines_arthome(self, move, plan, dest_location):
        vals_list = [{
            'move_id': move.id,
            'product_id': move.product_id.id,
            'lot_id': lot.id,
            'quantity': self.product_id.uom_id._compute_quantity(qty, move.product_uom),
            'product_uom_id': move.product_uom.id,
            'location_id': move.location_id.id,
            'location_dest_id': dest_location.id,
            'company_id': move.company_id.id,
            'picked': True,
        } for lot, qty, _unit_cost in plan]
        lines = self.env['stock.move.line'].create(vals_list)
        extra_vals = self._prepare_finished_extra_vals()
        if extra_vals:
            lines.write(extra_vals)
        return lines
