# -*- coding: utf-8 -*-
{
    'name': 'Helpdesk Odone',
    'summary': 'Personalizaciones para Helpdesk Odone',
    'description': '''
        - Campo Escalado a (Desarrollador/Consultor).
        - Campo Solución.
        - Campo Prioridad Cliente.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co',
    'category': 'Services/Helpdesk',
    'version': '19.0.0.0.1',
    'depends': [
        'helpdesk',
    ],
    'data': [
        # 'security/ir.model.access.csv',
        'views/helpdesk_ticket_views.xml',
        'views/helpdesk_stage_views.xml',
        'views/res_partner_views.xml',
    ],
    'license': 'LGPL-3',
}
