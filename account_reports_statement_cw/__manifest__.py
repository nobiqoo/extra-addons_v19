# -*- coding: utf-8 -*-
{
    'name': 'Estados de Cuentas - CargoWise',
    'summary': 'Filtro por Vendedor CW y columnas configurables en el informe Estados de cuentas',
    'description': '''
        Extiende el informe "Estados de cuentas" (account_reports_statement):

        - Filtro "Vendedor CW": muestra solo los documentos cuyo Vendedor CW
          (account.move.salesman_cw_id de account_cargowise_sync) sea uno de
          los seleccionados.
        - Columnas dinámicas: desde la configuración de columnas del informe se
          puede escoger cualquier campo de la factura (account.move) o de su
          contacto (res.partner), incluidos los creados con Studio, y se
          muestra como una columna más (también en PDF y XLSX).
    ''',
    'author': 'OdOne S.A.S',
    'website': 'https://www.odone.com.co/',
    'license': 'LGPL-3',
    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',
    'depends': [
        'account_reports_statement',
        'account_cargowise_sync',
    ],
    'data': [
        'views/account_report_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'account_reports_statement_cw/static/src/components/**/*',
        ],
    },
    'installable': True,
}
