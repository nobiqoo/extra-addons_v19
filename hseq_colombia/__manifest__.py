# -*- coding: utf-8 -*-
{'name': 'HSEQ Colombia (SG-SST, Calidad ISO 9001 y Ambiental ISO 14001)',
 'version': '19.0.4.0.0',
 'category': 'Human Resources',
 'summary': 'Sistema integrado HSEQ en un solo módulo: SG-SST con localización colombiana, Calidad ISO '
            '9001:2015, Gestión Ambiental ISO 14001:2015, bloqueo de pagos a contratistas, app móvil y '
            'manual',
 'description': '\n'
                'HSEQ Colombia – Sistema integrado de gestión para Odoo 19\n'
                '=========================================================\n'
                'Un solo módulo instalable de Od.One S.A.S. con:\n'
                '\n'
                '* Seguridad y salud en el trabajo: eventos, acciones, inspecciones, EPP, permisos de '
                'trabajo,\n'
                '  evaluación de riesgos, capacitaciones, brigadas y emergencias, cumplimiento legal y '
                'tableros.\n'
                '* Localización colombiana del SG-SST: Decreto 1072 de 2015, Res. 0312 de 2019, GTC 45, '
                'AT/EL y FURAT,\n'
                '  evaluaciones médicas, comités, auditoría y revisión por la dirección, contratistas, PESV, '
                'SGA,\n'
                '  higiene industrial y curso de 50/20 horas.\n'
                '* Sistema de Gestión de Calidad ISO 9001:2015: contexto (DOFA/PESTEL), partes interesadas, '
                'mapa y\n'
                '  caracterización de procesos, riesgos y oportunidades, listado maestro de documentos, '
                'metrología,\n'
                '  liberación y producto no conforme, PQRS y satisfacción del cliente, evaluación de '
                'proveedores,\n'
                '  revisión de requisitos del cliente, diseño y desarrollo, propiedad del cliente, '
                'comunicación,\n'
                '  autoevaluación 4.1–10.3, auditorías por proceso y revisión por la dirección.\n'
                '* Sistema de Gestión Ambiental ISO 14001:2015: aspectos e impactos con ciclo de vida, '
                'matriz legal\n'
                '  ambiental y evaluación del cumplimiento, residuos y RESPEL (categoría de generador, '
                'gestores y\n'
                '  certificados), consumos de recursos, monitoreos ambientales, emergencias ambientales,\n'
                '  autoevaluación 4.1–10.3, auditorías y revisión por la dirección.\n'
                '* Bloqueo de facturas y pagos a contratistas sin aportes a seguridad social verificados.\n'
                '* API de la app SST Móvil (Android e iOS).\n'
                '* Manual de usuario: se publica en Knowledge si la base lo tiene; si no, se abre en PDF.\n',
 'author': 'Od.One S.A.S.',
 'website': 'https://odone.com.co',
 'depends': ['base', 'mail', 'hr', 'hr_payroll_co', 'account', 'purchase_stock', 'sale_stock', 'survey'],
 'data': ['security/base/safety_security.xml',
          'security/base/ir.model.access.csv',
          'data/base/ir_sequence_data.xml',
          'data/base/ir_cron_data.xml',
          'data/base/mail_template_data.xml',
          'data/base/safety_default_data.xml',
          'data/base/safety_indicator_dashboard_data.xml',
          'report/base/safety_incident_report.xml',
          'views/base/safety_location_views.xml',
          'views/base/safety_incident_views.xml',
          'views/base/safety_action_views.xml',
          'views/base/safety_inspection_views.xml',
          'views/base/safety_ppe_views.xml',
          'views/base/safety_training_views.xml',
          'views/base/risk_assessment_views.xml',
          'views/base/permit_to_work_views.xml',
          'views/base/emergency_views.xml',
          'views/base/safety_compliance_views.xml',
          'views/base/safety_dashboard_views.xml',
          'views/base/safety_indicator_dashboard_views.xml',
          'views/base/menu.xml',
          'security/co/hse_co_security.xml',
          'security/co/ir.model.access.csv',
          'data/co/ir_sequence_data.xml',
          'data/co/ir_cron_data.xml',
          'data/co/hse_standard_data.xml',
          'data/co/hse_hazard_data.xml',
          'data/co/hse_certification_type_data.xml',
          'data/co/safety_regulation_co_data.xml',
          'data/co/hse_audit_data.xml',
          'data/co/hse_indicator_dashboard_data.xml',
          'data/co/hse_furat_data.xml',
          'data/co/hse_chemical_data.xml',
          'data/co/hse_pesv_data.xml',
          'data/co/hse_contractor_change_data.xml',
          'data/co/safety_regulation_co_extra_data.xml',
          'report/co/hse_reports.xml',
          'report/co/hse_extra_reports.xml',
          'views/co/hse_work_center_views.xml',
          'views/co/hr_views.xml',
          'views/co/hse_medical_views.xml',
          'views/co/safety_incident_views.xml',
          'views/co/hse_indicator_views.xml',
          'views/co/hse_assessment_views.xml',
          'views/co/hse_annual_plan_views.xml',
          'views/co/hse_audit_views.xml',
          'views/co/hse_hazard_matrix_views.xml',
          'views/co/hse_committee_views.xml',
          'views/co/permit_to_work_views.xml',
          'views/co/hse_contractor_views.xml',
          'views/co/hse_health_views.xml',
          'views/co/hse_change_policy_views.xml',
          'views/co/hse_pesv_views.xml',
          'views/co/hse_psychosocial_views.xml',
          'views/co/hse_chemical_views.xml',
          'views/co/hse_emergency_furat_views.xml',
          'views/co/menu.xml',
          'security/mobile/ir.model.access.csv',
          'security/mobile/mobile_security.xml',
          'views/mobile/mobile_views.xml',
          'security/qms/qms_security.xml',
          'security/qms/ir.model.access.csv',
          'security/ems/ems_security.xml',
          'security/ems/ir.model.access.csv',
          'data/qms/qms_sequence_cron_data.xml',
          'data/qms/qms_iso9001_data.xml',
          'data/qms/qms_dashboard_data.xml',
          'report/qms/qms_reports.xml',
          'views/qms/qms_shared_views.xml',
          'views/qms/qms_sst_inherit_views.xml',
          'views/qms/qms_planning_views.xml',
          'views/qms/qms_support_views.xml',
          'views/qms/qms_customer_supplier_views.xml',
          'views/qms/qms_operation_views.xml',
          'views/qms/menu.xml',
          'views/knowledge/hseq_manual_views.xml',
          'data/ems/ems_sequence_cron_data.xml',
          'data/ems/ems_data.xml',
          'data/ems/ems_dashboard_data.xml',
          'report/ems/ems_reports.xml',
          'views/ems/ems_views.xml',
          'views/ems/menu.xml',
          'views/res_config_settings_views.xml'],
 'assets': {'web.assets_backend': ['hseq_colombia/static/src/scss/safety_dashboard.scss',
                                   'hseq_colombia/static/src/js/safety_dashboard.js',
                                   'hseq_colombia/static/src/xml/safety_dashboard.xml',
                                   'hseq_colombia/static/src/scss/indicator_dashboard.scss',
                                   'hseq_colombia/static/src/js/indicator_dashboard.js',
                                   'hseq_colombia/static/src/xml/indicator_dashboard.xml']},
 'images': ['static/description/banner.png'],
 'installable': True,
 'application': True,
 'license': 'LGPL-3',
 'maintainer': 'Od.One S.A.S.',
 'post_init_hook': 'post_init_hook'}
