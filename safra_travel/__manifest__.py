# -*- coding: utf-8 -*-
{
    'name': 'Safra · Gestión de viajes',
    'summary': 'Solicitudes de viaje, tiquetes y hotel, anticipos y legalización de gastos de viaje con política y aprobaciones.',
    'description': """
Módulo de viajes de Safra (épica PT14303).

Fase 1:
* Viaje (VJ-AAAA-NNNN) con itinerario, plan de correría, meta del mes y alerta de legalizaciones vencidas.
* Solicitud de tiquetes y hotel por pasajero, con marca de extemporánea y PDF.
* Parámetros de política con vigencia, mantenidos por Financiera.
* Roles (viajero, jefe directo, compras y pagos, contabilidad, financiera) y reglas de visibilidad.
* Registro de aprobaciones (quién, cuándo, comentario), actividades y recordatorios a aprobadores.
""",
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Human Resources/Expenses',
    'version': '19.0.1.0.0',
    'depends': [
        'hr_expense_baseline',
        'sales_team',
        'crm',
    ],
    'data': [
        'security/safra_travel_security.xml',
        'security/ir.model.access.csv',
        'security/ir_rule.xml',
        'data/ir_sequence_data.xml',
        'data/mail_activity_type_data.xml',
        'data/safra_travel_policy_data.xml',
        'data/ir_cron_data.xml',
        'report/ticket_request_report.xml',
        'wizard/safra_travel_comment_wizard_views.xml',
        'views/safra_travel_policy_views.xml',
        'views/safra_travel_ticket_request_views.xml',
        'views/safra_travel_views.xml',
        'views/crm_team_views.xml',
        'views/hr_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': True,
}
