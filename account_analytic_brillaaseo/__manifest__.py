# -*- coding: utf-8 -*-
{
    'name': 'Analytic Accounting - Brillaaseo',
    'summary': '''
        Applies the analytic account type to the expense account of inventory consumption entries.
    ''',
    'description': '''
        - When stock goes to (or returns from) an inventory loss location, the location loss account
          is replaced by the product account that matches the analytic account type
          (expense, cost of sale, cost of operation), as account_analytic does for vendor bills.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'category': 'Accounting/Accounting',
    'license': 'LGPL-3',
    'version': '19.0.0.1',
    'depends': [
        'account_analytic',
        'stock_account',
    ],
    'data': [],
    'installable': True,
}
