# -*- coding: utf-8 -*-
{
    'name': "Agente Financiero",

    'summary': "Tablero de indicadores, diagnóstico financiero y agente de IA que explica las cifras y sugiere decisiones",

    'description': """
Agente Financiero
==================

Asistente para la gerencia construido sobre la contabilidad de Odoo. Las cifras
las calcula Odoo; la IA las interpreta:

* Homologación de cuentas a rubros de gestión y cubo financiero mensual.
* Tablero con puntaje de salud financiera (0-100), indicadores de liquidez,
  rentabilidad, endeudamiento, gestión y valoración con semáforo, tendencia de
  24 meses y comparación contra mes anterior, año anterior, presupuesto y meta.
* Modelos de diagnóstico: DuPont (3 y 5 factores), Z-Score de Altman, EVA y
  Balanced Scorecard.
* Explicación de variaciones con drill-down hasta el asiento (efecto precio,
  volumen y mezcla en ventas).
* Flujo de caja de 13 semanas, proyección de resultados a 12 meses y escenarios
  "qué pasa si".
* Evaluación de inversiones (VPN, TIR, payback, sensibilidad, impacto en caja e
  indicadores).
* Inventarios y TRM: rotación, cobertura, ABC-XYZ, punto de reorden y señales
  de compra y venta.
* Alertas por umbral y por anomalía, y resumen semanal por Discuss y correo.
* Informes financieros dinámicos sobre los rubros (motor de informes de Odoo):
  estado de resultados con EBITDA, situación financiera, flujo de efectivo por
  el método indirecto y modelo EBITDA y flujo de caja libre, con comparación de
  períodos, analítica, despliegue hasta el apunte y exportación a Excel y PDF.
* Agente de IA (OpenAI, Gemini o Claude con la API key del cliente) que solo
  usa herramientas del motor, con validador de cifras, auditoría y límite de
  consumo.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Accounting/Accounting',
    'version': '19.0.1.0.0',

    'depends': [
        'account',
        'analytic',
        'mail',
        'ai',
        'account_reports',
    ],

    'data': [
        'security/gf_security.xml',
        'security/ir.model.access.csv',

        'data/gf_rubro_data.xml',
        'data/gf_kpi_data.xml',
        'data/gf_glossary_data.xml',
        'data/ir_cron_data.xml',
        'data/ai_agent_data.xml',

        'wizards/gf_budget_generate_views.xml',
        'views/gf_rubro_views.xml',
        'views/gf_kpi_views.xml',
        'views/gf_budget_views.xml',
        'views/gf_alert_views.xml',
        'views/gf_investment_views.xml',
        'views/gf_scenario_views.xml',
        'views/gf_cash_views.xml',
        'views/gf_inventory_views.xml',
        'views/gf_drill_views.xml',
        'views/gf_query_views.xml',
        'views/gf_glossary_views.xml',
        'views/gf_ai_log_views.xml',
        'views/gf_report_views.xml',
        'report/gf_report_templates.xml',
        'views/gf_dashboard_action.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',

        'data/gf_report_legacy_data.xml',
        'data/gf_report_pl.xml',
        'data/gf_report_bs.xml',
        'data/gf_report_cf.xml',
        'data/gf_report_ebitda.xml',
        'views/gf_report_menus.xml',
    ],

    'assets': {
        'web.assets_backend': [
            'agente_financiero/static/src/**/*',
        ],
        'web.assets_tests': [
            'agente_financiero/static/tests/tours/**/*',
        ],
    },

    'post_init_hook': '_post_init_hook',

    'license': 'LGPL-3',
}
