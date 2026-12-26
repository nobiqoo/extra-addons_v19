# -*- coding: utf-8 -*-
{
    'name': 'Ilimitum - Integración de Clientes y Órdenes de Venta (POS)',
    'version': '19.0.1.0.0',
    'category': 'Sales/Point of Sale',
    'summary': (
        'API REST para que el sistema propio de Ilimitum cree/actualice clientes '
        'y órdenes de venta pendientes de recaudo en el Punto de Venta'
    ),
    'description': """ """,
    'author': 'odone-sas',
    'website': '',
    'license': 'LGPL-3',
    'depends': [
        'sale',
        'point_of_sale',
        'pos_sale',
        'pos_mandate_ilimitum',
        'l10n_co',
        'l10n_co_data_bloodo',
    ],
    'data': [
        'views/res_company_views.xml',
        'views/sale_order_views.xml',
        'views/res_partner_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
