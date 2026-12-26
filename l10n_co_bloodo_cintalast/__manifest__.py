# -*- coding: utf-8 -*-
{
    'name': 'Colombian E-Invoicing - CINTALAST',
    'summary': '''
        CINTALAST S.A.S customizations of the electronic invoice report.
    ''',
    'description': '''
        Electronic invoice report as it was in v15 for CINTALAST:
        - No unit of measure column in the invoice lines.
        - Totals only in the invoice currency (no second column in pesos).
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Accounting/Localizations/EDI',
    'version': '19.0.1.0.0',
    'depends': [
        'l10n_co_bloodo',
    ],
    'data': [
        'reports/account_move_templates.xml',
    ],
    'installable': True,
}
