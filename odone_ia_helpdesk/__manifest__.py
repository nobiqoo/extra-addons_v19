# -*- coding: utf-8 -*-
{
    'name': 'Odone IA Helpdesk',
    'summary': 'Diagnóstico automático de tickets de nómina con IA (Claude)',
    'description': """
Permite enviar un ticket de helpdesk al servidor de IA para que diagnostique
casos de nómina (módulo hr_payroll_co) contra la base del cliente en modo solo
lectura. Si el problema es de código, la IA aplica el fix en una rama
T<id_ticket> y crea el Pull Request para aprobación.

- Botón "Resolver con IA" en el ticket, controlado por grupo de seguridad.
- Estado del diagnóstico (esperando / recibido / error) con bloqueo de reenvío.
- Resultado del análisis en pestaña HTML dentro del ticket.
- Configuración del servidor IA (host, usuario, contraseña, API key) en la
  compañía.
- Campo "SSH conexión" y versión de Odoo en el cliente para la validación de
  solo lectura contra su base.
    """,
    'author': 'Odone SAS',
    'website': 'https://www.odone.com.co',
    'category': 'Helpdesk',
    'version': '19.0.1.0.0',
    'license': 'LGPL-3',
    'depends': ['helpdesk'],
    'data': [
        'security/ia_security.xml',
        'security/ir.model.access.csv',
        'data/ir_cron.xml',
        'views/ia_send_wizard_views.xml',
        'views/res_company_views.xml',
        'views/res_partner_views.xml',
        'views/helpdesk_ticket_views.xml',
    ],
    'installable': True,
    'application': False,
}
