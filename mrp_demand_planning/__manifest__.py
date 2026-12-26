# -*- coding: utf-8 -*-
{
    'name': "Planeación de la demanda",

    'summary': "Pronóstico estadístico, lead time real y stock de seguridad que alimentan el MPS y las reglas de reabastecimiento",

    'description': """
Planeación de la demanda
========================

Complementa el Plan Maestro de Producción (MPS) nativo: decide cuánto, cuándo y con
qué confianza, y el MPS sigue siendo la pantalla de ejecución.

- Perfiles de planeación con herencia y asignación en cascada (compañía, categoría,
  segmento ABC/XYZ, producto, producto por almacén).
- Segmentación ABC/XYZ recalculada por cron, con historia de cambios.
- Historia de demanda depurada: pedidos, facturas o entregas; devoluciones; venta
  perdida por quiebres; atípicos y picos no recurrentes con trazabilidad.
- Biblioteca de métodos de pronóstico (plugins) con selección automática por
  backtesting e intervalo de confianza.
- Lead time real de compras y fabricación (promedio, desviación, percentil) y alerta
  frente al teórico.
- Stock de seguridad por nivel de servicio con variabilidad de demanda y de lead
  time, políticas de lote, publicación idempotente al MPS o a las reglas mín/máx.
- Salud de datos maestros y ejecución por lotes en segundo plano.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Supply Chain/Manufacturing',
    'version': '19.0.1.0.0',

    'depends': [
        'mrp_mps',
        'purchase_stock',
        'sale_stock',
    ],

    'data': [
        'security/demand_planning_security.xml',
        'security/ir.model.access.csv',

        'data/demand_planning_data.xml',
        'data/ir_cron_data.xml',

        'views/demand_planning_profile_views.xml',
        'views/demand_planning_assignment_views.xml',
        'views/demand_planning_item_views.xml',
        'views/demand_planning_event_views.xml',
        'views/demand_planning_history_views.xml',
        'views/demand_planning_peak_views.xml',
        'views/demand_planning_forecast_views.xml',
        'views/demand_planning_run_views.xml',
        'views/demand_planning_leadtime_views.xml',
        'views/demand_planning_segment_views.xml',
        'views/demand_planning_report_views.xml',
        'views/demand_planning_minmax_change_views.xml',
        'views/stock_orderpoint_views.xml',
        'views/demand_planning_simulation_views.xml',
        'views/res_config_settings_views.xml',
        'views/demand_planning_menus.xml',
    ],

    'assets': {
        'web.assets_backend': [
            'mrp_demand_planning/static/src/analysis/*',
        ],
    },

    'license': 'LGPL-3',
}
