# -*- coding: utf-8 -*-
{
    'name': "Estados financieros y notas NIIF con IA",

    'summary': "Estados financieros NIIF comparativos y sus notas, configurables por compañía y redactados con IA",

    'description': """
Estados financieros y notas configurables
=========================================

Genera el juego de estados financieros NIIF (situación financiera, resultado
integral, cambios en el patrimonio y flujos de efectivo indirecto) y sus notas,
con hasta tres períodos comparativos, a partir de la contabilidad de Odoo o de
un balance de prueba cargado en Excel.

Todo es configurable como datos por compañía: clasificaciones, homologación de
cuentas, líneas, fórmulas, notas y validaciones. Las notas se redactan con IA
(Claude, OpenAI, Gemini o la app de IA de Odoo) y el juego se exporta a PDF y
Excel.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',

    'depends': [
        'account',
        'mail',
    ],

    'external_dependencies': {
        'python': ['openpyxl', 'xlsxwriter'],
    },

    'data': [
        'security/fs_security.xml',
        'security/ir.model.access.csv',
        'report/fs_report_pdf.xml',
        'wizards/fs_import_mapping_views.xml',
        'wizards/fs_import_balance_views.xml',
        'wizards/fs_ai_preview_views.xml',
        'views/fs_template_views.xml',
        'views/fs_report_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],

    'license': 'LGPL-3',
}
