# -*- coding: utf-8 -*-
{
    'name': "Vinculación de empleados con IA",

    'summary': "Completar con IA en la postulación: la IA lee la hoja de vida y los soportes, "
               "RR. HH. revisa y Crear empleado deja el empleado diligenciado",

    'description': """
Agente IA de vinculación de empleados - Colombia
================================================

Fase 1 de la especificación (HU-01 a HU-04):

- Botón "Completar con IA" en la postulación (desde la etapa configurada) y en el
  empleado como entrada alterna. Abre un expediente de vinculación que toma la hoja
  de vida adjunta y permite cargar soportes (cédula, certificados de EPS, AFP,
  cesantías, bancario, diplomas, formato de ingreso) en PDF, DOCX, JPG o PNG.
- La IA (Claude con el agente de IA de Odoo) clasifica cada archivo y propone cada
  campo con su confianza y el fragmento del documento del que salió. No extrae datos
  de salud.
- Revisión de RR. HH.: lo propuesto al lado del valor actual, resaltado si la
  confianza es baja; cada campo se acepta, edita o descarta.
- Al aprobar se escriben en la postulación el tipo de identificación, la cédula, la
  ciudad y la dirección. Lo demás se escribe cuando Crear empleado crea el empleado:
  tercero, información privada, contactos de emergencia, familia, referencias,
  educación, permiso de trabajo y cuenta bancaria; y al crear el contrato, la EPS,
  el fondo de pensiones, el de cesantías y el título del cargo.
- Reglas en código: la cédula prevalece sobre la hoja de vida, la cuenta solo sale
  del certificado bancario, valores de relleno y correos o teléfonos inválidos se
  dejan vacíos, cédula duplicada, menor de edad y diferencias entre documentos.
- Nunca activa contratos ni sobrescribe un dato sin aceptación en la revisión.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Human Resources/Recruitment',
    'version': '19.0.1.0.0',
    'countries': ['co'],

    'depends': [
        'hr_payroll_co',
        'hr_recruitment',
        'ai',
    ],

    'data': [
        'security/hr_ai_onboarding_security.xml',
        'security/ir.model.access.csv',
        'data/ai_agent_data.xml',
        'views/hr_ai_onboarding_views.xml',
        'views/hr_applicant_views.xml',
        'views/hr_employee_views.xml',
        'views/res_config_settings_views.xml',
    ],

    'license': 'LGPL-3',
}
