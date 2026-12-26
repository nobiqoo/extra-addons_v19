# -*- coding: utf-8 -*-
{
    'name': 'Budget legacy API (crossovered.budget.lines)',
    'summary': 'Read-only compatibility model so external integrations written for v16 '
               'can keep reading budget lines through the API after the upgrade',
    'description': """
Odoo 17+ replaced crossovered.budget.lines with budget.line. External systems that read
budgets by API (jsonrpc/xmlrpc) with the old model name fail after the upgrade.
This module exposes crossovered.budget.lines as a read-only SQL view over budget.line,
keeping the same ids and the v16 field names. It is a bridge: integrations should move
to budget.line (and to the JSON-2 API) and then this module can be uninstalled.
    """,
    'version': '19.0.1.0.0',
    'category': 'Accounting/Accounting',
    'author': 'Odone',
    'license': 'LGPL-3',
    'depends': ['account_budget'],
    'data': ['security/ir.model.access.csv'],
    'installable': True,
    'auto_install': False,
}
