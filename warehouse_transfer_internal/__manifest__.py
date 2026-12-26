# -*- coding: utf-8 -*-
{
    'name': "Inventario - Transferencias internas en dos pasos",

    'summary': "Transferencias internas en dos pasos",

    'description': """
Este módulo personaliza y extiende la funcionalidad del sistema de inventario para Transferencias internas en dos pasos.

- Cada usuario tiene uno o varios almacenes de origen asignados (Almacenes Asignados).
- Si tiene un solo almacén, la transferencia toma su tipo de operación y ubicación de origen automáticamente;
  si tiene varios, elige el Almacén Origen en el formulario.
- La entrega va a la ubicación de tránsito y, al validarla, se crea el recibo en el almacén destino.
- La devolución de un recibo de transferencia interna regresa a tránsito, no a Proveedores.
    """,

    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'LGPL-3',
    'category': 'Stock',
    'version': '19.0.0.0.1',

    # any module necessary for this one to work correctly
    'depends': ['stock', 'base'],

    # always loaded
    'data': [
        'security/ir.model.access.csv',
        'security/groups.xml',
        'views/res_users_views.xml',
        'views/stock_picking_views.xml',
        'views/menu_views.xml',
    ],
}
