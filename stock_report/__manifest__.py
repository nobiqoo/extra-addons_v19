# -*- coding: utf-8 -*-
{
    'name': 'Stock Reports',
    'summary': '''
        View and create reports
    ''',
    'description': '''
        - Informes de movimientos, valorización, transferencias y movimiento lento.
        - Aviso de productos reservados (antes sale_stock_reservation_reminder): acción
          programada diaria que envía al cliente y al asesor los productos reservados de
          cada pedido y crea la actividad "Gestionar despacho"; botón "Avisar reserva" en
          el pedido; envío del recordatorio por cliente desde varios pedidos.
        - Informe de reservas de pedidos (pedida, despachada, reservada, sin reservar)
          en pantalla, PDF y Excel, con el permiso "Ver todas las reservas".
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'contributors': [
        'Juan Arcos juanparmer@gmail.com'
    ],
    'category': 'Inventory/Inventory',
    'license': 'LGPL-3',
    'version': '19.0.0.0.1',
    'depends': ['date_range', 'report_xlsx', 'stock_account', 'sale_stock'],
    'data': [
        'security/ir.model.access.csv',
        'views/stock_move_template.xml',
        'views/stock_picking_template.xml',
        'views/stock_quant_views.xml',
        'report/stock_move_report.xml',
        'report/stock_valuation_report.xml',
        'report/stock_picking_report.xml',
        'wizard/stock_move_wizard.xml',
        'wizard/stock_valuation_wizard.xml',
        'wizard/slow_movement_report_wizard.xml',
        'security/sale_reservation_security.xml',
        'data/mail_activity_type_data.xml',
        'data/mail_template_data.xml',
        'data/ir_cron_data.xml',
        'views/res_config_settings_views.xml',
        'views/sale_order_views.xml',
        'views/stock_warehouse_views.xml',
        'views/sale_reservation_report_views.xml',
        'report/sale_reservation_report_templates.xml',
        'wizard/sale_reservation_reminder_wizard_views.xml',
    ],
}
