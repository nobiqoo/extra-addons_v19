# -*- coding: utf-8 -*-
{
    'name': 'Invoice Product Grouping',
    'summary': '''
        - Agrupar productos en la impresión PDF de facturas.
    ''',
    'description': '''
        - Permite consolidar varias líneas de factura en un único concepto al imprimir el PDF.
        - Checkbox para habilitar la agrupación por factura.
        - Asistente para mapear líneas a un producto de reemplazo, con agrupación masiva
          y etiqueta/cantidad editable por producto agrupado.
        - La agrupación afecta únicamente la presentación del PDF: no modifica las líneas
          de la factura, ni la contabilidad, ni el XML de la facturación electrónica.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'LGPL-3',
    'category': 'Accounting',
    'version': '19.0.0.0.1',
    'depends': [
        'account',
        'product',
        'l10n_co_bloodo',
    ],
    'data': [
        'security/ir.model.access.csv',
        'wizard/invoice_group_wizard_views.xml',
        'views/account_move_views.xml',
        'reports/report_invoice.xml',
    ],
    'installable': True,
}
