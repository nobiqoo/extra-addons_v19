# -*- coding: utf-8 -*-
{
    'name': 'Revisión de PILA con IA',
    'summary': 'Informe Excel de revisión de la planilla de aportes (PILA), '
               'motor de reglas normativas y asistente de IA multiproveedor',
    'description': """
Revisión de la planilla de aportes (PILA) de la nómina Od.One (hr_payroll_co)
==========================================================================
* Motor de reglas normativas (Res. 2388/2016 y modificatorias, Ley 100/1993,
  Ley 797/2003, Ley 1393/2010, ET art. 114-1, Decreto 1072/2015, Decreto 780/2016,
  Decreto 1990/2016, CST art. 132, Decreto 2090/2003, entre otras).
* Cruce de la planilla contra los conceptos de nómina, ausencias, novedades,
  historial salarial y la planilla del mes anterior.
* Informe Excel de revisión con 10 hojas, fórmulas vivas y sugerencias.
* Asistente de IA (Claude, OpenAI o Gemini) que analiza bases, conceptos y
  hallazgos, y propone correcciones sustentadas en la norma.
* Consultas al asistente sobre los errores de la planilla, un hallazgo o la norma.
* Aprendizaje: los descartes, correcciones, ajustes manuales y calificaciones del
  equipo de nómina quedan como criterios que usan las revisiones siguientes.
""",
    'author': 'OdOne S.A.S',
    'website': 'https://www.odone.com.co/',
    'category': 'Human Resources/Payroll',
    'version': '19.0.1.0.0',
    'license': 'OPL-1',
    'depends': ['hr_payroll_co'],
    'external_dependencies': {'python': ['xlsxwriter', 'requests']},
    'data': [
        'security/ir.model.access.csv',
        'security/security.xml',
        'data/hr_pila_review_rule_data.xml',
        'views/hr_pila_review_finding_views.xml',
        'views/hr_pila_review_rule_views.xml',
        'views/hr_pila_ai_query_views.xml',
        'views/hr_contribution_form_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}
