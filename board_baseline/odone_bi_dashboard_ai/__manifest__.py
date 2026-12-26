{
    'name': 'OdOne BI - Asistente IA',
    'version': '19.0.1.0.0',
    'summary': 'Crea hojas, gráficas, filtros y cálculos mediante una conversación',
    'category': 'Productivity/Dashboards',
    'author': 'OdOne S.A.S.',
    'license': 'LGPL-3',
    'depends': ['odone_bi_dashboard', 'ai'],
    'data': ['security/ai_security.xml', 'security/ir.model.access.csv', 'views/provider_views.xml',
             'data/provider_presets.xml', 'views/settings_views.xml'],
    'assets': {'web.assets_backend': [
        'odone_bi_dashboard_ai/static/src/assistant.js',
        'odone_bi_dashboard_ai/static/src/assistant.xml',
        'odone_bi_dashboard_ai/static/src/assistant.scss',
    ]},
    'installable': True,
}
