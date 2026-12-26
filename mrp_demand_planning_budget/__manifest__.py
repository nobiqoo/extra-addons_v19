# -*- coding: utf-8 -*-
{
    'name': "Planeación de la demanda: presupuesto comercial simulable",

    'summary': "Presupuesto por mes, asesor, cliente, producto y marca, con escenarios y simulación del MRP",

    'description': """
Presupuesto comercial simulable
===============================

- Presupuesto de ventas por mes y por asesor, cliente, marca, categoría o producto, en
  unidades o en valor. Se carga a mano, por importación o desde los Presupuestos
  comerciales (sale.budget.monthly).
- Versiones y escenarios: copiar un presupuesto con un factor (optimista, pesimista) sin
  tocar el original.
- Lo que no viene por producto se reparte a referencias por la mezcla histórica de ventas
  (de la marca, la categoría y el cliente) y el valor se convierte a unidades con el
  precio neto promedio real.
- Simulación del MRP desde el presupuesto: qué comprar o fabricar, cuánto y cuándo
  lanzarlo, sin crear órdenes.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Supply Chain/Manufacturing',
    'version': '19.0.1.0.0',

    'depends': [
        'mrp_demand_planning',
        'sale_baseline',
        'product_brand',
    ],

    'data': [
        'security/ir.model.access.csv',
        'security/demand_planning_budget_security.xml',
        'views/demand_planning_budget_views.xml',
        'views/demand_planning_simulation_views.xml',
    ],

    'license': 'LGPL-3',
}
