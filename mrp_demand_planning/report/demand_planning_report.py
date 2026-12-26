# -*- coding: utf-8 -*-
from odoo import fields, models, tools


class DemandPlanningReport(models.Model):
    """Planning board: history and forecast of every source in the same periods."""
    _name = 'demand.planning.report'
    _description = 'Tablero de planeación de la demanda'
    _auto = False
    _order = 'date'

    date = fields.Date('Periodo', readonly=True)
    kind = fields.Selection([('history', 'Historia'), ('forecast', 'Pronóstico')], 'Tipo', readonly=True)
    item_id = fields.Many2one('demand.planning.item', 'Producto a planear', readonly=True)
    run_id = fields.Many2one('demand.planning.run', 'Plan de demanda', readonly=True)
    is_last_run = fields.Boolean('Plan vigente', readonly=True)
    company_id = fields.Many2one('res.company', 'Compañía', readonly=True)
    product_id = fields.Many2one('product.product', 'Producto', readonly=True)
    categ_id = fields.Many2one('product.category', 'Categoría', readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', 'Almacén', readonly=True)
    abc_class = fields.Selection([('A', 'A'), ('B', 'B'), ('C', 'C')], 'ABC', readonly=True)
    xyz_class = fields.Selection([('X', 'X'), ('Y', 'Y'), ('Z', 'Z')], 'XYZ', readonly=True)
    qty_history = fields.Float('Historia original', readonly=True)
    qty_clean = fields.Float('Historia depurada', readonly=True)
    qty_lost = fields.Float('Venta perdida', readonly=True)
    qty_statistical = fields.Float('Estadístico', readonly=True)
    qty_low = fields.Float('Pronóstico bajo', readonly=True)
    qty_high = fields.Float('Pronóstico alto', readonly=True)
    qty_plan = fields.Float('Plan', readonly=True)
    qty_last_year = fields.Float('Año anterior', readonly=True)
    qty_demand = fields.Float('Demanda (depurada y plan)', readonly=True,
                              help='Historia depurada en el pasado y plan en el futuro, para verlas en una sola línea.')

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT h.id * 2 AS id, h.date, 'history' AS kind, h.item_id, NULL::integer AS run_id,
                       TRUE AS is_last_run, i.company_id, i.product_id, i.categ_id, i.warehouse_id,
                       i.abc_class, i.xyz_class,
                       h.qty_raw AS qty_history, h.qty_clean, h.qty_lost,
                       0.0 AS qty_statistical, 0.0 AS qty_low, 0.0 AS qty_high, 0.0 AS qty_plan,
                       0.0 AS qty_last_year, h.qty_clean AS qty_demand
                  FROM demand_planning_history h
                  JOIN demand_planning_item i ON i.id = h.item_id
                UNION ALL
                SELECT f.id * 2 + 1 AS id, f.date, 'forecast' AS kind, f.item_id, f.run_id,
                       f.run_id = i.last_run_id AS is_last_run, i.company_id, i.product_id, i.categ_id,
                       i.warehouse_id, i.abc_class, i.xyz_class,
                       0.0, 0.0, 0.0, f.qty_statistical, f.qty_low, f.qty_high, f.qty_final,
                       COALESCE(ly.qty_raw, 0.0), f.qty_final
                  FROM demand_planning_forecast f
                  JOIN demand_planning_item i ON i.id = f.item_id
                  LEFT JOIN demand_planning_history ly
                         ON ly.item_id = f.item_id AND ly.date = (f.date - INTERVAL '1 year')::date
            )
        """)
