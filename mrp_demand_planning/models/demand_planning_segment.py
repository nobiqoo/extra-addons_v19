# -*- coding: utf-8 -*-
import statistics

from dateutil.relativedelta import relativedelta

from odoo import api, fields, models

from .demand_planning_assignment import ABC, XYZ


class ProductProduct(models.Model):
    _inherit = 'product.product'

    dp_abc_class = fields.Selection(ABC, 'Clase ABC', readonly=True, index=True,
                                    help='A: los productos que suman el mayor valor vendido.')
    dp_xyz_class = fields.Selection(XYZ, 'Clase XYZ', readonly=True, index=True,
                                    help='X: demanda estable; Z: demanda muy variable.')
    dp_segment_date = fields.Date('Segmentado el', readonly=True)


class DemandPlanningSegmentHistory(models.Model):
    _name = 'demand.planning.segment.history'
    _description = 'Historia de segmentación ABC/XYZ'
    _order = 'date desc, id desc'

    date = fields.Date('Fecha', required=True, default=fields.Date.context_today)
    company_id = fields.Many2one('res.company', 'Compañía', required=True, index=True)
    product_id = fields.Many2one('product.product', 'Producto', required=True, index=True, ondelete='cascade')
    categ_id = fields.Many2one(related='product_id.categ_id', store=True)
    abc_class = fields.Selection(ABC, 'Clase ABC')
    xyz_class = fields.Selection(XYZ, 'Clase XYZ')
    previous_abc_class = fields.Selection(ABC, 'ABC anterior')
    previous_xyz_class = fields.Selection(XYZ, 'XYZ anterior')
    sales_value = fields.Monetary('Venta del periodo', currency_field='currency_id')
    currency_id = fields.Many2one(related='company_id.currency_id')
    cumulative_percent = fields.Float('% acumulado')
    variation_coefficient = fields.Float('Coeficiente de variación')

    @api.model
    def _cron_segment(self):
        for company in self.env['res.company'].search([]):
            self.with_company(company)._segment_company(company)

    def _segment_company(self, company):
        """ABC by sales value, cost or quantity (setting) and XYZ by coefficient of variation of the monthly quantity."""
        date_from = fields.Date.context_today(self).replace(day=1) - relativedelta(months=company.dp_segment_months)
        months = company.dp_segment_months
        self.env.cr.execute("""
            SELECT l.product_id,
                   date_trunc('month', so.date_order)::date AS month,
                   SUM(l.product_uom_qty * u.factor / u2.factor) AS qty,
                   SUM(l.price_subtotal / COALESCE(NULLIF(so.currency_rate, 0), 1)) AS value
              FROM sale_order_line l
              JOIN sale_order so ON so.id = l.order_id
              JOIN product_product pp ON pp.id = l.product_id
              JOIN product_template pt ON pt.id = pp.product_tmpl_id
              JOIN uom_uom u ON u.id = l.product_uom_id
              JOIN uom_uom u2 ON u2.id = pt.uom_id
             WHERE so.state = 'sale' AND so.company_id = %s AND so.date_order >= %s
               AND pt.is_storable
             GROUP BY 1, 2
        """, [company.id, date_from])
        rows = self.env.cr.fetchall()
        # History imported from a previous system counts as sales too
        imported = self.env['demand.planning.history.import']._read_group(
            [('company_id', '=', company.id), ('date', '>=', date_from)],
            ['product_id', 'date:month'], ['qty:sum', 'value:sum'])
        for product, month, qty, value in imported:
            rows.append((product.id, month, qty, value or qty * product.standard_price))
        quantities, values = {}, {}
        for product_id, month, qty, value in rows:
            months_qty = quantities.setdefault(product_id, {})
            months_qty[month] = months_qty.get(month, 0.0) + (qty or 0.0)
            values[product_id] = values.get(product_id, 0.0) + (value or 0.0)
        if company.dp_abc_basis != 'sale':
            Product = self.env['product.product'].with_company(company)
            for product_id, months_qty in quantities.items():
                qty = sum(months_qty.values())
                values[product_id] = qty if company.dp_abc_basis == 'qty' else qty * Product.browse(product_id).standard_price
        total = sum(values.values()) or 1.0
        today = fields.Date.context_today(self)
        products = self.env['product.product'].with_context(active_test=False).search([
            ('is_storable', '=', True), '|', ('company_id', '=', False), ('company_id', '=', company.id)])
        cumulative = 0.0
        ranking = sorted(products, key=lambda p: -values.get(p.id, 0.0))
        history = []
        for product in ranking:
            value = values.get(product.id, 0.0)
            cumulative += value
            percent = cumulative / total * 100
            if not value:
                abc = 'C'
            elif percent <= company.dp_abc_a_percent or cumulative == value:
                abc = 'A'
            elif percent <= company.dp_abc_b_percent:
                abc = 'B'
            else:
                abc = 'C'
            series = list(quantities.get(product.id, {}).values())
            series += [0.0] * (months - len(series))
            mean = statistics.mean(series) if series else 0.0
            cv = statistics.pstdev(series) / mean if mean else 0.0
            xyz = 'X' if mean and cv <= company.dp_xyz_x_cv else 'Y' if mean and cv <= company.dp_xyz_y_cv else 'Z'
            if (abc, xyz) != (product.dp_abc_class, product.dp_xyz_class):
                history.append({
                    'company_id': company.id, 'product_id': product.id, 'date': today,
                    'abc_class': abc, 'xyz_class': xyz,
                    'previous_abc_class': product.dp_abc_class, 'previous_xyz_class': product.dp_xyz_class,
                    'sales_value': value, 'cumulative_percent': percent if value else 100.0,
                    'variation_coefficient': cv,
                })
            product.write({'dp_abc_class': abc, 'dp_xyz_class': xyz, 'dp_segment_date': today})
        self.create(history)
        return True
