# -*- coding: utf-8 -*-

from odoo import api, models
from odoo.tools import SQL


class StockQuant(models.Model):
    _inherit = 'stock.quant'

    @api.depends('company_id', 'location_id', 'owner_id', 'product_id', 'quantity')
    def _compute_value(self):
        """Misma lógica de stock_account, pero busca las ubicaciones valoradas una vez por
        compañía: el core llama product._with_valuation_context() por cada quant, que hace un
        search de stock.location en cada iteración. Al agrupar Existencias con la columna Valor
        (value:sum calcula todos los quants del grupo) eso eran ~110.000 queries por request."""
        self.fetch(['company_id', 'location_id', 'owner_id', 'product_id', 'quantity', 'lot_id'])
        self.value = 0
        for company, quants in self.grouped('company_id').items():
            if not company:
                continue
            valuation_env = quants.product_id.with_company(company)._with_valuation_context().env
            for quant in quants:
                if not quant.location_id or not quant.product_id or\
                        not quant.location_id._should_be_valued() or\
                        quant._should_exclude_for_valuation() or\
                        quant.product_id.uom_id.is_zero(quant.quantity):
                    continue
                if quant.product_id.lot_valuated:
                    quantity = quant.lot_id.with_company(company).with_context(owners=[False, self.env.company.partner_id.id]).product_qty
                    value = quant.lot_id.with_company(company).total_value
                else:
                    quantity = quant.product_id.with_env(valuation_env).qty_available
                    value = quant.product_id.with_company(company).total_value
                if quant.product_id.uom_id.is_zero(quantity):
                    continue
                quant.value = quant.quantity * value / quantity

    @api.model
    def action_view_inventory(self):
        """Inventario físico abre con el filtro 'Con existencias': oculta los quants en cero o
        negativos que no tienen un conteo pendiente (los negativos siguen en 'Stock negativo')."""
        action = super().action_view_inventory()
        action['context'] = dict(action.get('context') or {}, search_default_with_stock_arthome=True)
        return action

    def _order_field_to_sql(self, alias, field_name, direction, nulls, query):
        if field_name in ('inventory_quantity_auto_apply', 'available_quantity'):
            self._check_field_access(self._fields[field_name], 'read')
            sql_field = SQL("COALESCE(%s, 0)", self._field_to_sql(alias, 'quantity', query))
            if field_name == 'available_quantity':
                sql_field = SQL(
                    "(%s - COALESCE(%s, 0))",
                    sql_field, self._field_to_sql(alias, 'reserved_quantity', query))
            return SQL("%s %s %s", sql_field, direction, nulls)
        return super()._order_field_to_sql(alias, field_name, direction, nulls, query)

    def _convert_records(self, records, *, log=lambda a: None, savepoint):
        """Al importar el conteo, el lote por nombre se busca en el producto de la fila.

        El importador resuelve el lote solo por nombre: si el mismo número está en varios
        productos avisa "varias coincidencias" (y la pantalla lo pinta como error de bloqueo),
        y si el número no existe en ningún producto falla porque un lote no se crea solo con
        el nombre. Aquí se usa el lote de ese nombre del producto de la fila y, si no lo tiene,
        se crea para ese producto y la compañía de la ubicación."""
        raw_lots = []
        pending = []

        def _track(records):
            for record, extras in records:
                raw_lots.append(record.get('lot_id'))
                yield record, extras

        def _log(message):
            if message.get('field') == 'lot_id':
                pending.append(message)
            else:
                log(message)

        converted_records = super()._convert_records(_track(records), log=_log, savepoint=savepoint)
        for dbid, xid, record, info in converted_records:
            lot_messages = pending[:]
            pending.clear()
            lot = self._import_lot_by_product_arthome(raw_lots[-1], record)
            if lot:
                record['lot_id'] = lot.id
            else:
                for message in lot_messages:
                    log(message)
            yield dbid, xid, record, info

    def _import_lot_by_product_arthome(self, raw_lot, record):
        """Lote de la fila importada para su producto; vacío si la fila no aplica (lote por
        ID o ID externo, sin lote, o producto sin seguimiento): ahí sigue el estándar."""
        Lot = self.env['stock.lot']
        if not self.env.context.get('import_file') or not raw_lot or len(raw_lot) != 1:
            return Lot
        lot_name = raw_lot[0].get(None)
        product = self.env['product.product'].browse(record.get('product_id'))
        if not lot_name or not product or product.tracking == 'none':
            return Lot
        location = self.env['stock.location'].browse(record.get('location_id'))
        company = location.company_id or self.env.company
        lot = Lot.search([
            ('name', '=', lot_name),
            ('product_id', '=', product.id),
            ('company_id', 'in', [company.id, False]),
        ], limit=1)
        if not lot:
            try:
                with self.env.cr.savepoint():
                    lot = Lot.create({'name': lot_name, 'product_id': product.id, 'company_id': company.id})
            except Exception:  # noqa: BLE001
                # El mensaje estándar del importador explica la fila que no se pudo resolver.
                return Lot
        return lot
