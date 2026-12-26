# -*- coding: utf-8 -*-
{
    'name': 'Purchase Import',
    'summary': '''
        Importaciones: costos en destino, mercancía en tránsito y Zona Franca con traslados parciales
    ''',
    'description': '''
        - Importaciones por orden de compra o recepción, con reparto de fletes, seguros, arancel y
          gastos por producto (pestaña Costos) y arancel e IVA teóricos frente a lo facturado.
        - Flujo de validación desde la importación o desde la recepción, con recepciones parciales.
        - Tipos de importación con control de mercancía en tránsito: la factura del proveedor del
          exterior pasa a tránsito (146505) y los gastos quedan en 146510/146515 hasta la recepción,
          que libera el valor y crea el costo en destino.
        - Zona Franca: traslados parciales con su declaración, facturas específicas, lotes e ingreso
          a bodega solo por lo trasladado, con el costo por producto de cada traslado.
        - Informe de mercancía en tránsito, importación en los asientos y anulaciones sin reversión.
        - El flujo desde la recepción, el arancel e IVA teóricos, el tránsito, la Zona Franca y el
          cargue de lotes se activan por compañía en Ajustes > Compras > Importaciones > Funciones
          avanzadas de importación (inactivo por defecto: flujo y cálculos anteriores).
    ''',
    'author': 'OdOne S.A.S.',
    'contributors': [
        'Juan Arcos juanparmer@gmail.com'
    ],
    'website': 'https://www.odone.com.co/',
    'category': 'Inventory/Purchase',
    'license': 'LGPL-3',
    'version': '19.0.0.0.1',
    'depends': [
        'product_brand',
        'purchase_stock',
        'stock_landed_costs',
        'report_xlsx',
        'base_import',
    ],
    'data': [
        'security/res_groups_security.xml',
        'security/ir_rule_security.xml',
        'security/ir.model.access.csv',
        'security/transit_ir_rule_security.xml',
        'data/account_incoterms_data.xml',
        'data/ir_sequence_data.xml',
        'data/ir_ui_menu_data.xml',
        'data/res_partner_data.xml',
        'data/stock_picking_data.xml',
        'views/account_incoterms_view.xml',
        'views/account_move_view.xml',
        'views/product_template_view.xml',
        'views/purchase_import_view.xml',
        'views/purchase_order_view.xml',
        'views/res_config_settings_views.xml',
        'views/stock_landed_view.xml',
        'views/stock_move_line_view.xml',
        'views/stock_picking_view.xml',
        'views/stock_move_dim_view.xml',
        'views/purchase_order_report_views.xml',
        'views/purchase_order_simple_report_views.xml',
        'reports/purchase_import_report.xml',
        'views/import_dim_wizard_views.xml',
        'reports/transit_report.xml',
        'views/transit_policy_wizard_views.xml',
        'views/transit_report_wizard_views.xml',
        'views/import_lot_import_views.xml',
        'views/zf_lot_import_views.xml',
        'views/zf_ingress_wizard_views.xml',
        'views/purchase_import_type_views.xml',
        'views/purchase_import_transit_views.xml',
        'views/import_zf_transfer_views.xml',
        'views/transit_purchase_import_views.xml',
        'views/transit_account_move_views.xml',
        'views/transit_product_template_views.xml',
        'views/transit_stock_picking_views.xml',
        'views/transit_menus.xml',
        'data/purchase_import_advanced_data.xml',
    ],
}
