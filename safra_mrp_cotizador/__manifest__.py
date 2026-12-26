# -*- coding: utf-8 -*-
{
    'name': 'Safra · Orden de producción desde el cotizador',
    'summary': 'Una orden de producción por persiana con componentes y medidas de corte calculados por el cotizador web.',
    'description': """
Al confirmar una cotización de website_quotes_safra, el pedido de venta lanza la
ruta Fabricar + Bajo pedido y Odoo crea una orden de producción por persiana.
Este módulo reemplaza los componentes de la lista de materiales plantilla por los
reales de esa persiana (tela, cenefa en tela, tubo, mecanismo, soporte, terminal,
cabezal, kit de motor) con sus medidas de corte por pieza, y deja las órdenes de
trabajo de las etapas que corresponden a la ruta del producto.
""",
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Manufacturing/Manufacturing',
    'version': '19.0.1.0.0',
    'depends': [
        'website_quotes_safra',
        'sale_mrp',
    ],
    'data': [
        'views/mrp_views.xml',
        'views/sale_order_views.xml',
    ],
    'installable': True,
    'application': False,
}
