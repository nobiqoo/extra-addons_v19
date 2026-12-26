# -*- coding: utf-8 -*-
{
    'name': 'Conversión de Referencias con Trazabilidad de Lotes',
    'summary': '''
        Convierte una referencia en otra mediante una orden de fabricación, conservando los lotes y el costo
    ''',
    'description': '''
        Permite marcar una lista de materiales como "LdM de conversión" (un único componente rastreado por lote
        que se convierte en un producto final también rastreado por lote). Al producir la orden de fabricación,
        el sistema genera automáticamente un lote del producto final por cada lote consumido, con la misma
        cantidad (por el factor de conversión) y el mismo nombre del lote de origen (con prefijo/sufijo opcional),
        copia las fechas del lote y deja el vínculo "Lote de origen" visible en el informe de trazabilidad.
        Si el producto final tiene valoración por lote, cada lote hereda el costo unitario de su lote de origen.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Manufacturing/Manufacturing',
    'version': '19.0.0.0.1',
    'depends': [
        'mrp_account',
    ],
    'data': [
        'views/mrp_bom_views.xml',
        'views/mrp_production_views.xml',
        'views/stock_lot_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'mrp_lot_conversion_arthome/static/src/xml/stock_traceability_report_backend.xml',
        ],
    },
    'installable': True,
}
