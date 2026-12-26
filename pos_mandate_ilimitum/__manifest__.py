# -*- coding: utf-8 -*-
{
    'name': 'POS Mandate Invoicing - Ilimitum',
    'summary': 'Mandate invoicing flow for the Driving Exams service (POS and accounting)',
    'description': '''
        Custom flow for Ilimitum's Driving Exams service sold through the Point of Sale:

        - "Mandate Invoicing" flag on products.
        - Point of Sale field on the Sales Order, to filter orders per POS.
        - Sales Order confirmation guard: mandate products cannot be mixed with other
          products nor repeated in the same order.
        - Pin Purchase default journal in the POS settings, used for the collection
          entry of mandate-invoicing orders at session close.
        - Read-only POS orders that come from an integration (lines, quantities,
          prices and customer), unless the user belongs to the "Edit Integration
          Orders" group.
        - Special accounting entries at POS session close for mandate-invoicing
          products (collection bridge / Patrimonio Autonomo postings), driven by a
          dedicated configuration model.

        Receiving Service Orders from SGFA and creating the corresponding Sales
        Order is out of scope for this module (built elsewhere).
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'LGPL-3',
    'category': 'Sales/Point of Sale',
    'version': '19.0.1.0.0',
    'depends': [
        'sale',
        'point_of_sale',
        'pos_sale',
        'pos_hr',
        'account',
        'sgfa_sale_integration',
    ],
    'data': [
        'security/pos_mandate_security.xml',
        'security/ir.model.access.csv',
        'views/product_template_views.xml',
        'views/res_config_settings_views.xml',
        'views/sale_order_views.xml',
        'views/sale_order_line_views.xml',
        'views/pos_mandate_billing_config_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'pos_mandate_ilimitum/static/src/**/*',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
}
