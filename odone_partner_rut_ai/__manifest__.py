# -*- coding: utf-8 -*-
{
    'name': "Terceros desde el RUT con IA",

    'summary': "Crea o actualiza el tercero leyendo su RUT (formulario 001 DIAN)",

    'description': """
Terceros desde el RUT - Colombia
================================

El usuario carga el RUT (PDF, JPG o PNG) y Odoo propone el tercero con sus datos
fiscales: NIT y DV, tipo de documento, razón social o nombres y apellidos, dirección,
ciudad por código DANE, correo, teléfonos, actividades CIIU, responsabilidades
tributarias y posición fiscal. Nada se crea sin que el usuario lo confirme.

- Lectura híbrida: el PDF digital lo lee un parser por las posiciones del formulario;
  la IA solo completa lo que el parser no pudo leer y los RUT escaneados o fotografiados.
- Cualquier proveedor de IA: Claude, ChatGPT o Gemini con el agente de IA de Odoo (el
  mismo conector del agente de causación DIAN), o conexión directa a cualquier API
  compatible con OpenAI (DeepSeek, Mistral, Groq, OpenRouter, xAI, Azure, Ollama...).
- Validaciones: DV con módulo 11, duplicados por NIT, ciudad por código DANE, CIIU de
  la tabla de actividades y vigencia del RUT.
- Posición fiscal elegida entre las existentes (por su configuración DIAN o su nombre):
  régimen simple, gran contribuyente autorretenedor, gran contribuyente, responsable de
  IVA o no responsable (declarante o no); nunca crea posiciones nuevas.
- Resolución DIAN de grandes contribuyentes y autorretenedores: los NIT de la lista
  cargada se califican aunque su RUT todavía no lo diga.
- "Actualizar con RUT": diferencias campo a campo y solo se aplica lo marcado.
- Cuenta bancaria desde el certificado bancario: banco, tipo, número y titular validados
  (el NIT del titular debe ser el del tercero); la cuenta queda sin confianza hasta que
  un usuario autorizado la valide.
- El RUT queda adjunto al tercero y el chatter registra canal, usuario y proveedor de IA.
- Actualización masiva desde Documentos: los RUT subidos a una carpeta actualizan el tercero
  con su NIT en segundo plano; los datos de contacto se aplican solos (el chatter guarda el
  valor anterior) y los tributarios, lo leído por IA sobre un dato existente y lo que no
  pasa las validaciones quedan por revisar. No crea terceros.
    """,

    'author': "OdOne S.A.S",
    'website': "https://www.odone.com.co/",

    'category': 'Accounting/Localizations',
    'version': '19.0.1.0.0',
    'countries': ['co'],

    'depends': [
        'base_setup',
        'contacts',
        'documents',
        'account',
        'l10n_co_data_bloodo',
        'account_tax',
        'ai',
        'ai_anthropic',
    ],

    'data': [
        'security/partner_rut_security.xml',
        'security/ir.model.access.csv',
        'security/rut_update_security.xml',
        'data/ai_agent_data.xml',
        'data/rut_update_data.xml',
        'views/account_fiscal_position_views.xml',
        'views/rut_dian_taxpayer_views.xml',
        'views/res_config_settings_views.xml',
        'wizard/rut_partner_wizard_views.xml',
        'wizard/bank_certificate_wizard_views.xml',
        'views/res_partner_views.xml',
        'views/rut_update_views.xml',
    ],
    'license': 'LGPL-3',
}
