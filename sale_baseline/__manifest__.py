# -*- coding: utf-8 -*-
{
    'name': 'Sale Baseline',
    'summary': '''
        Sale Baseline
    ''',
    'description': '''
        - Restringir la edición del campo de vendedor en ventas y facturas (Política).
        - Permite agregar una etiqueta y bloquear al cliente que no ha comprado en los últimos meses (Política).
        - No permite confirmar el pedido de venta si no hay cantidades disponibles.
        - Presupuestos comerciales y de recaudo: metas mensuales por asesor, distribución
          por categoría, planificación semanal, análisis y tablero de cumplimiento.
        - Estado de actividad del cliente (activo / inactivo) según su última venta confirmada.
        - Historial de precios por cliente: consulta de solo lectura de los precios facturados
          por referencia y cliente, con acceso desde la línea del pedido de venta.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Sales',
    'version': '19.0.0.0.1',
    'depends': ['account_voucher', 'sale_stock', 'sale_management', 'sale_purchase_baseline', 'mrp'],
    'data': [
        'security/ir.model.access.csv',
        'security/sale_baseline_groups.xml',
        'data/ir_cron_data.xml',
        'views/res_config_settings_views.xml',
        'views/sale_order_views.xml',
        'views/account_move_views.xml',
        'views/product_product_views.xml',
        'views/product_category_views.xml',
        'views/res_partner_views.xml',
        'views/profitability_report_views.xml',
        'views/stock_picking_views.xml',
        'wizard/profitability_report_wizard_views.xml',
        'security/sale_budget_security.xml',
        'views/sale_budget_views.xml',
        'views/sale_customer_activity_views.xml',
        'data/sale_customer_activity_cron.xml',
        'security/sale_price_history_security.xml',
        'views/sale_price_history_views.xml',
        'views/sale_order_price_history_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'sale_baseline/static/src/sale_budget_dashboard.js',
            'sale_baseline/static/src/sale_budget_dashboard.xml',
            'sale_baseline/static/src/sale_budget_dashboard.scss',
        ],
    },
}
