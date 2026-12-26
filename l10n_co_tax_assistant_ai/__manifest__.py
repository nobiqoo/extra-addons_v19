# -*- coding: utf-8 -*-
{
    'name': "Asistente de impuestos IA",

    'summary': "Borradores de las declaraciones de retención (F350), IVA (F300), ICA y ReteICA",

    'description': """
Asistente de impuestos IA - Colombia
====================================

Arma desde la contabilidad del periodo el borrador de las declaraciones de retención en
la fuente (F350), IVA (F300), ICA y ReteICA de Bogotá y de otros municipios, con el
detalle hasta los apuntes, los cuadres contra las cuentas de impuestos y los papeles de
trabajo. La IA revisa el concepto tributario de cada línea y deja un anexo de
observaciones; los valores del formulario los calcula siempre Odoo.

Formularios, renglones, conceptos, tarifas, UVT y calendario se parametrizan por fecha de
vigencia. No presenta, no firma ni paga ante la DIAN ni ante los municipios.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Accounting/Localizations',
    'version': '19.0.1.0.0',
    'countries': ['co'],

    'depends': [
        'account_accountant',
        'account_tax',
        'l10n_co_bloodo',
        'ai',
        'ai_app',
        'ai_anthropic',
    ],

    'data': [
        'security/tax_assistant_security.xml',
        'security/ir.model.access.csv',

        'data/ai_agent_data.xml',
        'data/l10n_co_tax_year_data.xml',
        'data/l10n_co_tax_concept_data.xml',
        'data/l10n_co_tax_form_f350_data.xml',
        'data/l10n_co_tax_form_f300_data.xml',
        'data/l10n_co_tax_municipal_data.xml',
        'data/ir_cron_data.xml',

        'views/l10n_co_tax_year_views.xml',
        'views/l10n_co_tax_form_views.xml',
        'views/l10n_co_tax_concept_views.xml',
        'views/account_tax_views.xml',
        'views/l10n_co_tax_municipality_views.xml',
        'views/l10n_co_tax_config_views.xml',
        'views/res_config_settings_views.xml',
        'views/l10n_co_tax_ai_run_views.xml',
        'views/l10n_co_tax_return_views.xml',
        'views/l10n_co_tax_review_views.xml',
        'views/l10n_co_tax_outputs_views.xml',
        'wizards/l10n_co_tax_concept_assign_wizard_views.xml',
        'views/tax_assistant_menus.xml',
    ],

    'post_init_hook': 'post_init_hook',
    'license': 'LGPL-3',
}
