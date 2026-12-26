# -*- coding: utf-8 -*-
{
    'name': 'Purchase Import - Flujo de Validación PR (obsoleto)',
    'summary': '''
        Obsoleto: integrado en purchase_import. Actualícelo y luego desinstálelo.
    ''',
    'description': '''
        El flujo por recepción (validar la recepción desde Inventario/Compras, estado
        «Recepción parcial» y cierre al recibir el 100 %) ahora está en purchase_import,
        en Ajustes > Compras > Importaciones > Flujo de validación.
        Al actualizar este módulo se activa ese flujo en todas las compañías para conservar
        el comportamiento; después se puede desinstalar sin perder datos.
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
        'data/res_company_data.xml',
    ],
}
