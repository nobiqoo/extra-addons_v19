# -*- coding: utf-8 -*-

{
    'name': 'Aumento automático IPC en Suscripciones',
    'summary': 'Aumento anual automático del valor de las suscripciones según el IPC',
    'author': "OdOne S.A.S.",
    'contributors': ["Jorge Cerquera jorgeandresc05@gmail.com"],
    'website': "https://www.odone.com.co/",
    'category': 'Sales/Subscriptions',
    'version': '19.0.0.0.0',
    'license': 'AGPL-3',
    'depends': [
        'sale_subscription',
    ],
    'description': '''

Aumento automático por IPC en suscripciones
========================

Permite registrar el IPC anual y aplicar automáticamente el aumento
del valor de la mensualidad a las suscripciones que cumplen un año
desde su fecha de inicio.

''',
    'data': [
        'security/ir.model.access.csv',
        'views/ipc_year_views.xml',
        'views/res_config_settings_views.xml',
        'views/sale_order_views.xml',
        'data/ir_cron.xml',
    ],
}
