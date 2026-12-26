# -*- coding: utf-8 -*-
{
    'name': "Revisión de provisiones de nómina con asistente IA",

    'summary': "Informe auditable de provisiones (cesantías, intereses, prima, vacaciones "
               "e indemnización) con conciliación contable, validaciones y asistente IA",

    'description': """
Revisión de provisiones de nómina
=================================

Revisión por empresa y fecha de corte de las provisiones de la nómina propia
(hr_payroll_co), tanto en el modelo por porcentajes como en el de consolidación:

* Una línea por empleado y concepto con saldo inicial, provisión, pagos, ajustes,
  saldo final, obligación recalculada (simulación de la liquidación con el motor de
  nómina, sin generar documentos) y saldo contable por cuenta y tercero.
* Traza paso a paso de cada línea con fórmula, valores, norma y documentos fuente.
* 18 reglas de validación parametrizables con severidad, justificación y aprobación.
* Exportación a Excel (8 hojas) como papel de trabajo para el revisor fiscal.
* Asistente IA (OpenAI, Gemini o Claude, según los agentes del módulo AI) que analiza
  el acumulado, explica diferencias y responde cómo se calculó un valor usando
  herramientas de solo lectura, con seudónimos, registro de consultas y presupuesto.
* Lecciones aprendidas a partir de la retroalimentación del usuario, que se envían a
  la IA en las siguientes revisiones y se pueden convertir en reglas.

El cálculo de la nómina no cambia: la revisión, la simulación y la IA corren aparte,
en segundo plano y por lotes.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Human Resources/Payroll',
    'version': '19.0.1.0.0',

    'depends': [
        'hr_payroll_co',
        'account',
        'mail',
        'ai',
        'ai_app',
    ],

    'external_dependencies': {
        'python': ['xlsxwriter'],
    },

    'data': [
        'security/provision_review_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'data/hr_provision_concept_data.xml',
        'data/hr_provision_rule_data.xml',
        'data/ir_cron_data.xml',
        'data/ai_agent_data.xml',
        'wizards/hr_provision_wizard_views.xml',
        'views/hr_provision_review_views.xml',
        'views/hr_provision_review_line_views.xml',
        'views/hr_provision_review_issue_views.xml',
        'views/hr_provision_rule_views.xml',
        'views/hr_provision_ai_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],

    'post_init_hook': '_post_init_create_agents',

    'license': 'LGPL-3',
}
