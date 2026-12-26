# -*- coding: utf-8 -*-
{
    'name': 'Fuerza de Campo',
    'summary': 'App móvil (PWA) offline para mercaderistas, impulsadores y supervisores: '
               'ruteros, visitas geolocalizadas, reporte del punto de venta, agotados y orden de surtido.',
    'description': '''
        Backend y app móvil de fuerza de campo.

        - Usuarios de campo sin usuario de Odoo (documento + PIN, token por dispositivo).
        - Puntos de venta georreferenciados con geocerca y ruteros que generan visitas.
        - App móvil instalable (PWA) en Android y iOS, servida en /ff/app, que trabaja sin conexión
          y sincroniza por una API REST propia (/ff/api/v1).
        - Check-in y check-out con ubicación, precisión, foto con marca de agua y controles antifraude.
        - Checklists de cómo se encontró y cómo se entregó el punto de venta.
        - Agotados que generan orden de surtido, pedido de venta sugerido y actividad al ejecutivo.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'category': 'Sales/Field Force',
    'license': 'OPL-1',
    'version': '19.0.1.0.0',
    'depends': [
        'base_geolocalize',
        'mail',
        'hr',
        'sale',
    ],
    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',
        'data/data.xml',
        'views/ff_field_user_views.xml',
        'views/ff_route_views.xml',
        'views/ff_visit_views.xml',
        'views/ff_checklist_views.xml',
        'views/ff_replenishment_views.xml',
        'views/ff_misc_views.xml',
        'views/ff_app_release_views.xml',
        'views/res_partner_views.xml',
        'views/sale_order_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
}
