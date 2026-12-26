# -*- coding: utf-8 -*-
{
    'name': 'Coordinadora (transportista)',
    'summary': 'Guías, rótulos, cotización, anulación y seguimiento de Coordinadora integrados al despacho de Odoo.',
    'description': """
Transportista Coordinadora para Odoo 19 (delivery.carrier), integrado a las entregas y al rutero (lotes de traslado):

* Modo SOAP (servicio actual de Safra: Guias_generarGuia, Guias_imprimirRotulos, Guias_anularGuia).
* Modo Suite REST (OAuth2 client_credentials: /suite/guias, /etiquetas/imprimir, /cotizador/nacional).
* Seguimiento por push (webhook /coordinadora/push/tracking con secreto) y consulta JSON-RPC (Seguimiento.simple).
* Generación de guías desde el rutero (stock.picking.batch), una por grupo de entregas del mismo destino, con reintento si Coordinadora la rechaza.
* Anulación de guía con motivo y revisión diaria (6:30 a. m.) de las guías anuladas.
""",
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Inventory/Delivery',
    'version': '19.0.1.0.0',
    'depends': ['stock_delivery', 'stock_picking_batch'],
    'external_dependencies': {'python': ['requests']},
    'data': [
        'security/ir.model.access.csv',
        'views/delivery_carrier_views.xml',
        'views/stock_picking_views.xml',
        'data/coordinadora_cron.xml',
    ],
    'installable': True,
    'application': False,
}
