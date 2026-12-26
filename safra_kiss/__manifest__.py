# -*- coding: utf-8 -*-
{
    'name': 'Safra · Integración con KISS (corte)',
    'summary': 'API para que KISS (optimización y ejecución del corte) lea órdenes y lotes de Odoo y registre consumo, retazos y avance.',
    'description': """
Escenario Safra: todo en Odoo salvo el corte, que se queda en KISS.

* API de negocio sobre la API JSON-2 nativa de Odoo 19 (modelo safra.kiss.api, Bearer API key).
* Endpoint /kiss/order/OrderList compatible con el contrato de SIRIUS.
* Idempotencia por request_id y bitácora de integración (safra.kiss.log).
* Lotes con dimensiones (retazos BR de tela y barras PBR de perfil).
* Aviso a KISS cuando el rollo llega a la mesa (PATCH /logistics/material).
""",
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Manufacturing/Manufacturing',
    'version': '19.0.1.0.0',
    'depends': [
        'safra_mrp_cotizador',
        'mrp',
        'stock',
    ],
    'external_dependencies': {'python': ['requests']},
    'data': [
        'security/safra_kiss_security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron.xml',
        'views/safra_kiss_log_views.xml',
        'views/stock_views.xml',
        'views/maestros_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'installable': True,
    'application': False,
}
