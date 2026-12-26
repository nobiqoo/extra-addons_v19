# -*- coding: utf-8 -*-
{
    'name': 'Inventario - Bamicol',
    'version': '19.0.1.0.0',
    'summary': 'Bloque de firma de quien recibe en los reportes de traslados y botón Imprimir de traslados hechos',
    'description': """
Funcionalidades:

- Bloque de firma de quien recibe (Recibe, Nombre, Cédula, Fecha) al final de los reportes Operaciones de recolección y Recibo de entrega.
- En los traslados hechos, el botón Imprimir genera el reporte Operaciones de recolección en lugar del Recibo de entrega (este sigue disponible en el menú Imprimir).
""",
    'author': 'OdOne S.A.S',
    'website': 'https://www.odone.com',
    'category': 'Inventory/Inventory',
    'depends': ['stock'],
    'data': [
        'report/stock_report_templates.xml',
        'views/stock_picking_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
    'license': 'LGPL-3',
}
