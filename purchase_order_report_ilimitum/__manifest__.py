# -*- coding: utf-8 -*-
{
    'name': 'Purchase Order Report - Ilimitum',
    'summary': '''
        - Customized Purchase Order PDF report for Ilimitum.
    ''',
    'description': '''
        Adds to the standard Purchase Order PDF report, without replacing its layout:
        - Product internal reference (Code) per order line.
        - Analytic distribution per order line.
        - Created by / Authorized by, next to the Buyer.
        - Vendor and shipping address emails.
        - Company-wide observations, set in Purchase settings, after the order observations.
        - Total amount expressed in words.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'LGPL-3',
    'category': 'Purchase',
    'version': '19.0.1.0.0',
    'depends': [
        'purchase',
        'purchase_stock',
        'analytic',
    ],
    'data': [
        'report/purchase_order_report_templates.xml',
        'views/res_config_settings_views.xml',
    ],
    'installable': True,
    'auto_install': False,
}
