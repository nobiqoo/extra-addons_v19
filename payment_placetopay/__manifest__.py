# -*- coding: utf-8 -*-
{
    'name': 'Payment Provider: Place To Pay',
    'summary': 'Integración de pasarela de pagos Place To Pay con Odoo',
    'description': '''
        Pasarela de pago Place To Pay para Odoo.
        Este módulo permite integrar la pasarela de pago Place To Pay con Odoo, facilitando
        la gestión de pagos en línea para empresas que operan en Colombia y otros países de América Latina.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co',
    'category': 'Accounting/Payment Providers',
    'version': '19.0.0.0.1',
    'depends': ['payment'],
    'data': [
        'data/ir_cron_data.xml',
        'views/payment_placetopay_templates.xml',
        'views/payment_provider_views.xml',
        'data/payment_provider_data.xml',  # Depends on views/payment_placetopay_templates.xml
    ],
    'post_init_hook': 'post_init_hook',
    'uninstall_hook': 'uninstall_hook',
    'license': 'LGPL-3',
}
