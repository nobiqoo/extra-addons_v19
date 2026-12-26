{
    'name': "HSEQ - Núcleo SG-SST",
    'summary': "Núcleo del sistema HSEQ y SG-SST para Colombia: sedes, procesos, ARL, "
               "matriz legal, acciones, motor de reglas y calendario hábil",
    'description': """
Núcleo común de los módulos hseq_*: centros de trabajo, procesos, clases de
riesgo, ARL con historial por compañía, normas y matriz legal, acción genérica
con reprogramaciones y verificación de eficacia, calendario hábil con festivos
de Colombia, motor de reglas (plazos, alertas, escalamiento y bloqueos), mixin
de evidencia con huella SHA-256 y puente abstracto con la nómina.
""",
    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",
    'category': 'Human Resources/HSEQ',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': [
        'mail',
        'portal',
        'hr',
    ],
    'data': [
        'security/hseq_security.xml',
        'security/ir.model.access.csv',
        'security/hseq_rules.xml',

        'data/hseq_risk_class_data.xml',
        'data/hseq_sequence_data.xml',
        'data/hseq_norm_data.xml',
        'data/hseq_cron_data.xml',
        'data/hseq_holiday_data.xml',

        'wizard/hseq_holiday_generate_views.xml',

        'views/hseq_menus.xml',
        'views/hseq_risk_class_views.xml',
        'views/hseq_work_center_views.xml',
        'views/hseq_process_views.xml',
        'views/hseq_arl_views.xml',
        'views/hseq_norm_views.xml',
        'views/hseq_legal_requirement_views.xml',
        'views/hseq_action_views.xml',
        'views/hseq_holiday_views.xml',
        'views/hseq_rule_views.xml',
        'views/res_company_views.xml',
        'views/hr_employee_views.xml',
        'views/hr_job_views.xml',
    ],
    'installable': True,
    'application': True,
}
