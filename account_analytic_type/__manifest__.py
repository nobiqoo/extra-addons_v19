# -*- coding: utf-8 -*-
{
    'name': 'Analytic Account Type',
    'summary': '''
        Payroll type, project and cost center on analytic accounts.
    ''',
    'description': '''
        - Payroll type, project and cost center on analytic accounts.
    ''',
    'author': 'OdOne S.A.S.',
    'contributors': [
        'Jorge Cerquera jorgec@odone.com.co'
    ],
    'website': 'https://www.odone.com.co/',
    'category': 'Accounting/Accounting',
    'license': 'LGPL-3',
    'version': '19.0.0.1',
    'depends': [
        'analytic',
        'project',
    ],
    'data': [
        'views/account_analytic_view.xml',
        'views/project_project_views.xml',
    ],
}
