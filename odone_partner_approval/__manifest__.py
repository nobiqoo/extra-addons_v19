# -*- coding: utf-8 -*-
{
    'name': "Activación de terceros y SAGRILAFT",

    'summary': "El tercero nuevo queda por aprobar para ventas y compras; documentos SAGRILAFT opcionales",

    'description': """
Activación de terceros - Colombia
=================================

Con la opción encendida en Ajustes (por compañía), todo tercero nuevo queda "Por aprobar" y
no se puede usar en ventas, compras, facturas ni pagos hasta que lo aprueben, con la app de
Aprobaciones de Odoo (aprobadores, mínimo de aprobaciones y orden configurables).

- Habilitaciones separadas para ventas y compras.
- Solicitud de aprobación automática al crear el tercero, o con el botón del contacto.
- SAGRILAFT opcional: documentos requeridos por tipo de tercero, con vigencia; mientras
  falte uno obligatorio o esté vencido no se puede aprobar.
- Los terceros que ya existían al instalar quedan aprobados.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Sales/Contacts',
    'version': '19.0.1.0.0',

    'depends': [
        'contacts',
        'sale',
        'purchase',
        'account',
        'approvals',
    ],

    'data': [
        'security/partner_approval_security.xml',
        'security/ir.model.access.csv',
        'data/approval_category_data.xml',
        'data/sagrilaft_document_type_data.xml',
        'views/sagrilaft_views.xml',
        'views/res_partner_views.xml',
        'views/approval_request_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'license': 'LGPL-3',
}
