# -*- coding: utf-8 -*-
{
    'name': 'Informe Flujo de Caja Presupuestal',
    'version': '19.0.1.0.0',
    'category': 'Accounting/Accounting',
    'summary': 'Tipos de Concepto jerarquizados e Informe de Flujo de Caja Presupuestal',
    'description': """
Informe Flujo de Caja Presupuestal
""",
    'author': 'Odone S.A.S.',
    'website': 'https://odone.com.co',
    'license': 'LGPL-3',
    'depends': ['account', 'account_reports'],
    'data': [
        'security/ir.model.access.csv',
        'views/account_concept_type_views.xml',
        'views/account_account_views.xml',
        'data/account_flujo_caja_report.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
