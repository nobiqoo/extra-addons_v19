{
    'name': 'Geoflora - Legalización de FACTURAS',
    'version': '19.0.1.1.1',
    'summary': 'Reversión de FACTURAS y factura acumulada con o sin FE con cartera por documento de origen',
    'description': 'Reversión de facturas provisionales y generación de FE acumulada con cuotas, trazabilidad y filtros.',
    'category': 'Accounting/Accounting',
    'author': 'OdOne S.A.S.',
    'license': 'LGPL-3',
    'depends': ['sale_geoflora', 'l10n_co_bloodo'],
    'data': [
        'security/ir.model.access.csv',
        'views/account_journal_views.xml',
        'views/account_move_views.xml',
        'wizard/legalization_views.xml',
    ],
    'installable': True,
}
