# -*- coding: utf-8 -*-
{
    'name': "Documentation Alpha",

    'summary': "Módulo de Documentación Alpha",

    'description': """
        - Campo 'Documentación' en el modelo 'Res Partner' con control de perfileria
        - Vista de árbol con filtro de Documentación
    """,

    'author': 'OdOne S.A.S.',
    'website': "https://www.odone.com.co",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/15.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'Partner',
    'version': '19.0.0.0.1',
    'license': 'AGPL-3',

    # any module necessary for this one to work correctly
    'depends': ['base', 'sale', 'purchase'],

    # always loaded
    'data': [
        # 'security/ir.model.access.csv',
        'security/security.xml',
        'views/res_partner.xml',
        'views/sale_order_views.xml',
        'views/purchase_order_views.xml',
    ],
}

