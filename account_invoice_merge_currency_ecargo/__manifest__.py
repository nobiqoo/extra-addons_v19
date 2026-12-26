# -*- coding: utf-8 -*-
{
    'name': 'Account Invoice Merge Currency Ecargo',
    'summary': '''
        Allows merging draft invoices in different currencies, choosing the
        final currency through a wizard.
    ''',
    'description': '''
        Extends the CargoWise invoice merge feature (account_cargowise_sync)
        to allow merging draft invoices expressed in different currencies:
        - A wizard lets the user pick the target currency of the merged
          invoice.
        - Invoice lines keep their original amount, currency and source
          document for traceability.
        - While the merged invoice is in draft state, the currency can be
          changed again as many times as needed; the lines are always
          recomputed from their original amount using Odoo's standard
          exchange rate, never from the last converted value.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': [
        'account_cargowise_sync',
    ],
    'data': [
        'security/ir.model.access.csv',
        'wizards/account_invoice_merge_currency_wizard_views.xml',
        'views/account_move_views.xml',
    ],
    'application': False,
}
