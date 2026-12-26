# -*- coding: utf-8 -*-
{
    'name': "Contact Baseline",

    'summary': "Modulo para ajustes en Contactos",

    'description': """
Agregara restriccion para no crear contactos duplicados
    """,

    'author': "Odone",
    'website': "https://www.odone.com.co",

    # Categories can be used to filter modules in modules listing
    # Check https://github.com/odoo/odoo/blob/15.0/odoo/addons/base/data/ir_module_category_data.xml
    # for the full list
    'category': 'Sales/CRM',
    'version': '17.1',

    # any module necessary for this one to work correctly
    'depends': ['contacts'],

    # always loaded
    'data': [],

    # license
    'license': 'LGPL-3',
}
