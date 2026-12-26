{
    'name': 'SGFA - Trazabilidad en Orden de Venta',
    'version': '19.0.1.0.0',
    'category': 'Sales/Sales',
    'summary': 'Campo de trazabilidad "Orden SGFA" en la Orden de Venta y API REST de integración con SGFA',
    'description': """ """,
    'author': 'odone-sas',
    'website': '',
    'license': 'LGPL-3',
    'depends': ['sale'],
    'data': [
        'views/sale_order_views.xml',
        'views/res_company_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
