# -*- coding: utf-8 -*-
{
    'name': 'Arthome - Centro de costos por línea de negocio en ventas',
    'summary': '''
        Asigna automáticamente el centro de costos de cada línea de venta cruzando
        las líneas de negocio del vendedor con la línea del grupo de inventario
    ''',
    'description': '''
        - Maestro de líneas de negocio, cada una asociada a una cuenta analítica
          (centro de costos) del plan analítico que se configure.
        - Mapeo configurable Categoría de producto → lineas de negocio; las
          subcategorías heredan el mapeo de su ancestro más cercano.
        - Mapeo configurable Vendedor → Líneas autorizadas y línea base.
        - Cálculo automático en la línea de venta:
            * Caso 1: vendedor con una sola línea → siempre esa línea.
            * Caso 2: vendedor multilínea → línea del producto dentro de las
              autorizadas.
            * Caso 3: varias coincidencias → prevalece la línea específica
              sobre la general.
            * Caso 4: sin mapeo o sin coincidencia → línea base del vendedor y
              marca de revisión.

        - Reporte de asignación analítica con los casos aplicados y las líneas
          pendientes de revisión.
        - Solo Administradores de Ventas o de Contabilidad modifican el mapeo o
          sobrescriben manualmente la distribución.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Sales',
    'version': '19.0.1.0.0',
    'depends': ['sale_stock'],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'views/sale_business_line_views.xml',
        'views/product_category_views.xml',
        'views/sale_salesperson_business_line_views.xml',
        'views/sale_order_views.xml',
        'views/sale_order_line_report_views.xml',
        'views/stock_picking_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
}
