from odoo import models


class StockMove(models.Model):
    _inherit = 'stock.move'

    def _get_consumption_location_account(self):
        """Cuenta de pérdida de la ubicación de inventario que usa el asiento del consumo,
        con el mismo criterio de stock_account: primero la ubicación origen (devolución)."""
        self.ensure_one()
        if self.location_id.valuation_account_id:
            location = self.location_id
        else:
            location = self.location_dest_id
        if location.usage != 'inventory':
            return self.env['account.account']
        return location.valuation_account_id

    def _get_consumption_analytic_distribution(self):
        """Distribución analítica del consumo: la de la transferencia si la maneja; si no, la del movimiento."""
        self.ensure_one()
        picking = self.picking_id
        if picking and 'analytic_distribution' in picking._fields and picking.analytic_distribution:
            return picking.analytic_distribution
        return self._get_analytic_distribution()

    def _get_account_move_line_vals(self):
        line_vals_list = super()._get_account_move_line_vals()
        location_account = self._get_consumption_location_account()
        if not location_account:
            return line_vals_list

        product = self.product_id.with_company(self.company_id)
        for line_vals in line_vals_list:
            if line_vals.get('account_id') != location_account.id:
                continue
            distribution = line_vals.get('analytic_distribution') or self._get_consumption_analytic_distribution()
            target_account = self.env['account.analytic.account']._get_accountant_target_account(
                product, distribution)
            if target_account:
                line_vals['account_id'] = target_account.id
        return line_vals_list
