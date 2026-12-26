# -*- coding: utf-8 -*-
{
    'name': "Nómina Colombiana - Requisición de Personal",

    'summary': "Requisición de personal (RH-F-008) con aprobaciones y vacante automática en Reclutamiento",

    'description': """
        Digitaliza el formato de requisición de personal:
        - Requisición con flujo de aprobación (RH y aprobadores del área).
        - Al aprobarse genera o amplía la vacante (hr.job) en Reclutamiento.
        - Trazabilidad requisición, candidatos, empleados y contratos de la localización.
        - Precarga del empleado y del contrato con los datos de la requisición.
        - Reporte PDF con el diseño del formato.
        - Etapas configurables de la requisición.
        - Radicación por Mesa de ayuda con un formulario de Encuestas y ticket sincronizado.
        - Proyecto en la requisición y botón "Requisiciones de personal" en el proyecto.
        - Menú "Solicitar personal" en el sitio web que abre el formulario.
        - Motivos de requisición configurables.
        - Distribución de una requisición en requisiciones hijas (una por persona o por grupos).
        - Ciudad, dirección, auxilio, cuenta analítica y género que se llevan al empleado y al contrato.
        - Tipos de bono o auxilio configurables.
        - Estado Distribuida y envío masivo a aprobación desde Acciones.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Human Resources/Recruitment',
    'version': '19.0.0.0.1',
    'license': 'LGPL-3',

    'depends': [
        'hr_payroll_co',
        'hr_recruitment',
        'helpdesk',
        'project',
        'survey',
        'website',
    ],

    'data': [
        'security/security.xml',
        'security/ir.model.access.csv',

        'data/ir_sequence_data.xml',
        'data/hr_personnel_requisition_stage_data.xml',
        'data/hr_personnel_requisition_reason_data.xml',
        'data/helpdesk_data.xml',
        'data/mail_activity_type_data.xml',
        'data/hr_work_location_data.xml',

        'report/hr_personnel_requisition_report.xml',

        'wizards/hr_requisition_reject_wizard_views.xml',
        'wizards/hr_requisition_split_wizard_views.xml',
        'wizards/hr_requisition_submit_wizard_views.xml',

        'views/hr_personnel_requisition_views.xml',
        'views/hr_personnel_requisition_stage_views.xml',
        'views/hr_personnel_requisition_reason_views.xml',
        'views/hr_personnel_requisition_allowance_views.xml',
        'views/hr_department_views.xml',
        'views/hr_job_views.xml',
        'views/hr_applicant_views.xml',
        'views/hr_employee_views.xml',
        'views/hr_contract_views.xml',
        'views/hr_work_location_views.xml',
        'views/res_config_settings_views.xml',
        'views/helpdesk_views.xml',
        'views/survey_views.xml',
        'views/menus.xml',

        'data/survey_data.xml',
        'data/website_data.xml',
    ],

    'installable': True,
    'auto_install': False,
    'application': False,
}
