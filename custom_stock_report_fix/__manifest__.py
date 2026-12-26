{
    'name': 'Custom Stock Report Fix',
    'version': '19.0.1.0.0',
    'category': 'Inventory',
    'author': "Odone SAS",
    'summary': 'Corrige la dirección en el reporte de picking interno',
    'description': """
    Este módulo reemplaza la dirección del partner en las transferencias internas por la dirección del almacén destino en el reporte de picking.
    """,
    'depends': ['stock'],
    'data': [
        'views/report_picking_override.xml',
    ],
    'installable': True,
    'auto_install': False,
    'application': False,
    'license': 'LGPL-3',
}
