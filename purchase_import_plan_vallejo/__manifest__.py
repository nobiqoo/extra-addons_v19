# -*- coding: utf-8 -*-
{
    'name': 'Purchase Import - Plan Vallejo',
    'summary': 'Control de cupo Plan Vallejo sobre Compras e Importaciones',
    'description': '''
        Módulo técnico que extiende Compras e Importaciones para controlar
        los cupos (asignaciones) de Plan Vallejo: valores comprometidos y
        utilizados, vigencias, Fecha de levante, validación de cupo y bloqueo
        por exceso con autorización por grupo.
        No crea una aplicación propia: sus menús viven en Compras > Configuración.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'category': 'Inventory/Purchase',
    'license': 'LGPL-3',
    'version': '19.0.0.0.1',
    'depends': [
        'purchase_import',
    ],
    'data': [
        'security/res_groups_security.xml',
        'security/ir_rule_security.xml',
        'security/ir.model.access.csv',
        'views/plan_vallejo_allocation_views.xml',
        'views/plan_vallejo_detail_views.xml',
        'views/product_template_views.xml',
        'views/purchase_order_views.xml',
        'views/purchase_import_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
}
