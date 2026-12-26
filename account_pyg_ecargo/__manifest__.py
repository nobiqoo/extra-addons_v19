# -*- coding: utf-8 -*-
{
    'name': 'P&L by Position - Purchase Commitments',
    'summary': 'Standalone P&L by position and Commissions reports including confirmed, '
               'not-yet-invoiced purchase order commitments',
    'description': '''
        Standalone reimplementation of the "P&L by position" and "Commissions" reports that
        adds the pending amount of confirmed Purchase Orders as a "commitment". Has no
        dependency on account_pyg, so it works stand-alone once account_pyg is uninstalled.

        - P&L by Position (Purchase Orders): report including accounting execution and PO commitments.
        - P&L by Position (Purchase Orders, Dynamic): wizard with dynamic filters.
        - P&L by Position (Purchase Orders) - Filters: reusable filter templates.
        - Commissions Report (Purchase Orders): analytic report including accounting execution and
          PO commitments.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'category': 'Accounting/Accounting',
    'version': '19.0.2.0.0',
    'license': 'LGPL-3',
    'depends': [
        'account',
        'purchase',
        'report_xlsx',
    ],
    'data': [
        'security/ir.model.access.csv',
        'security/pyg_report_ecargo_security.xml',
        'data/ir_actions_server_data_ecargo.xml',
        'views/pyg_position_report_filter_ecargo_views.xml',
        'views/pyg_report_ecargo_views.xml',
        'views/pyg_analytic_report_ecargo_views.xml',
        'reports/pyg_position_reports_ecargo.xml',
        'reports/pyg_position_report_ecargo_template.xml',
        'wizards/pyg_position_wizard_ecargo_views.xml',
        'wizards/pyg_analytic_position_wizard_ecargo_views.xml',
        'views/pyg_menus_ecargo.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'account_pyg_ecargo/static/src/js/pyg_position_filter_ecargo.js',
            'account_pyg_ecargo/static/src/xml/pyg_position_filter_ecargo.xml',
            'account_pyg_ecargo/static/src/css/table.css',
        ],
    },
}
