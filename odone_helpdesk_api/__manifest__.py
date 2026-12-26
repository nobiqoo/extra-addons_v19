# -*- coding: utf-8 -*-
{
    'name': 'OdOne Helpdesk API',
    'summary': 'API REST para consultar tickets de helpdesk, leer su chatter y comentar',
    'description': '''
        Expone un endpoint REST para consultar un ticket de helpdesk
        a partir de su ID, retornando su título, contenido (descripción)
        y sus archivos adjuntos. Con una llave asociada a un usuario también
        lee el chatter del ticket y publica notas o respuestas a su nombre.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Helpdesk',
    'version': '19.0.1.2.0',
    'depends': ['helpdesk', 'hr', 'mail'],
    'data': [
        'security/helpdesk_api_security.xml',
        'security/ir.model.access.csv',
        'data/api_key_data.xml',
        'data/helpdesk_api_cron.xml',
        'data/mail_template.xml',
        'views/helpdesk_api_config_views.xml',
    ],
}
