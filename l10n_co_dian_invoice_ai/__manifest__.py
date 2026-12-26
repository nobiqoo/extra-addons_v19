# -*- coding: utf-8 -*-
{
    'name': "l10n_co_dian_invoice_ai",

    'summary': "DIAN received documents synchronizer and AI agent that posts their vendor bills",

    'description': """
DIAN received documents and vendor bill agent - Colombia
========================================================

Synchronization: imports the received documents from the DIAN catalog with a token URL
obtained from DIAN, fetches their XML through the GetXmlByDocumentKey web service, sends
the RADIAN events and registers the electronic invoices that arrive by mail. Documents
can be linked to purchase orders and vendor bills.

Agent: takes the DIAN documents with the XML loaded whose purchase order is approved, creates
the vendor bill from the purchase order, crosses it against the XML, reviews its taxes
and posts it when everything matches. Anything that does not match stays as a draft or
in the exceptions view for the accountant, whose corrections become rules for the agent.

Each company decides whether a purchase order is required: always, except for some
vendors, or never. Without order the bill is built from the XML lines, with the product
found by the vendor code or the default product of the vendor; storable products always
need an order, so they are received before being invoiced.

Amounts are always computed by Odoo. The checks that allow posting, and the RADIAN
events, are plain code: the model cannot skip the former nor send the latter.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Accounting/Localizations',
    'version': '19.0.1.0.0',
    'countries': ['co'],

    'depends': [
        'accountant',
        'l10n_co_bloodo',
        'purchase',
        'account_tax',
        'ai_app',
        'ai_anthropic',
    ],

    'data': [
        'security/dian_invoice_intake_groups.xml',
        'security/dian_ai_security.xml',
        'security/ir.model.access.csv',
        'security/dian_sync_security.xml',
        'security/dian_document_xml_security.xml',

        'data/dian_sync_data.xml',
        'data/dian_document_xml_cron.xml',
        'data/dian_invoice_intake_sequence.xml',
        'data/dian_document_actions_data.xml',
        'data/ai_agent_data.xml',
        'data/ir_cron_data.xml',
        'data/dian_ai_rule_bank.xml',

        'views/dian_document_base_views.xml',
        'views/dian_sync_views.xml',
        'views/dian_document_events_views.xml',
        'views/dian_document_xml_views.xml',
        'views/dian_sync_xml_views.xml',
        'views/dian_invoice_intake_views.xml',
        'views/fetchmail_server_views.xml',
        'views/history_dian_event_views.xml',
        'views/res_company_views.xml',
        'wizards/dian_invoice_synchronizer_views.xml',
        'wizards/dian_document_link_purchase_order_wizard_views.xml',
        'wizards/dian_event_send_wizard_views.xml',
        'wizards/dian_document_xml_fetch_wizard_views.xml',

        'views/dian_ai_config_views.xml',
        'views/dian_ai_rule_views.xml',
        'views/dian_ai_run_views.xml',
        'views/dian_document_views.xml',
        'views/account_move_views.xml',
        'views/res_partner_views.xml',
        'views/res_config_settings_views.xml',
        'wizards/dian_ai_explain_wizard_views.xml',
        'views/dian_ai_menus.xml',
    ],

    'license': 'LGPL-3',
}
