# -*- coding: utf-8 -*-
{
    'name': 'OdOne Task API',
    'summary': 'API endpoint para consultar tareas de proyecto',
    'description': '''
        Expone un endpoint REST para consultar tareas de proyecto
        que están en etapa "Por planificar", tienen tag "Desarrollo"
        y descripción válida.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Project',
    'version': '19.0.1.1.0',
    'depends': ['project', 'hr', 'mail'],
    'data': [
        'security/task_api_security.xml',
        'security/ir.model.access.csv',
        'data/api_key_data.xml',
        'data/task_api_cron.xml',
        'data/mail_template.xml',
        'views/task_api_config_views.xml',
    ],
}
