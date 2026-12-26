# -*- coding: utf-8 -*-
{
    'name': 'Safra · Fórmulas de la lista de materiales',
    'summary': 'Catálogo de fórmulas por campo general (tela, tubo, perfil…) y cálculo de los '
               'componentes de la orden de fabricación con lo que el cliente eligió en el portal.',
    'description': """
Fase 1: catálogo de campos generales, variables, fórmulas globales y específicas,
grupos de insumo por atributo y tablas por rangos; carga y exportación desde Excel
con validación previa; simulador «Probar fórmulas»; generación de la LdM estándar
de cada sistema.

Fase 2: la orden de fabricación que crea el pedido del portal (rutas Fabricar +
MTO) calcula sus consumos con las fórmulas enlazadas a la LdM estándar, guarda la
fórmula y la versión de cada consumo y, si algo falla, deja la línea del pedido en
revisión, crea una actividad para ingeniería y no confirma la orden hasta pulsar
«Recalcular componentes». Incluye la orden de corte en PDF.
""",
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Manufacturing/Manufacturing',
    'version': '19.0.1.0.0',
    'depends': [
        'safra_mrp_cotizador',
        'mail',
    ],
    'external_dependencies': {'python': ['openpyxl']},
    'data': [
        'security/safra_formula_security.xml',
        'security/ir.model.access.csv',
        'views/safra_formula_ayuda.xml',
        'views/safra_formula_field_views.xml',
        'views/safra_formula_views.xml',
        'views/safra_formula_variable_views.xml',
        'views/safra_component_group_views.xml',
        'views/safra_range_table_views.xml',
        'views/safra_system_views.xml',
        'views/mrp_views.xml',
        'views/sale_order_views.xml',
        'views/product_template_views.xml',
        'views/res_config_settings_views.xml',
        'wizards/safra_formula_simulator_views.xml',
        'wizards/safra_formula_import_views.xml',
        'wizards/safra_formula_asistentes_views.xml',
        'report/orden_corte.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
}
