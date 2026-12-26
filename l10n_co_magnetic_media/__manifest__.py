# -*- coding: utf-8 -*-
{
    'name': "Informes de Medios Magnéticos",
    'summary': """
        Información exógena DIAN y distrital con asistente de IA: formatos por año gravable, norma,
        relación de cuentas, validaciones y limpieza de datos.
    """,
    'description': """
Medios magnéticos (información exógena)
=======================================

- Formatos nacionales DIAN y distritales de Bogotá, con su consulta SQL o con el motor por
  especificación de columnas (si la DIAN agrega o cambia una columna, no hay que tocar SQL).
- Configuración por año gravable: cada año se copia del anterior con sus cuentas.
- Registro de resoluciones, especificación por formato y año, y comparación determinística contra
  la configuración vigente. Los cambios se aceptan línea por línea, con usuario y fecha.
- Relación de cuentas con propuestas (año anterior, reglas aprendidas o asistente de IA) y
  aprobación; las de confianza baja no se aprueban en bloque.
- Validaciones antes de exportar: cuadre con la balanza por grupo de cuentas, cuentas sin
  relacionar, signo contrario a la naturaleza, retenciones sin pago y terceros incompletos.
- Limpieza de datos con hojas de Alertas y Limpieza, historial de ejecuciones y lecciones aprendidas.

El asistente de IA está en el módulo l10n_co_magnetic_media.
    """,
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'category': 'Account',
    "version": "19.0.0.1",
    "license": "LGPL-3",
    'depends': [
        'account_accountant',
        'l10n_co_data_bloodo',
        'hr_payroll_co',
        'ai_app',
        'ai_anthropic',
    ],
    'data': [
        # Primero: absorbe el antiguo módulo l10n_co_magnetic_media_ai donde estaba instalado
        'data/mag_media_merge_ai_module.xml',
        # security
        'security/ir.model.access.csv',
        'security/mag_media_security.xml',
        'security/mag_media_ai_security.xml',
        # 'data/res_country_data.xml',
        # 'data/res.country.csv',
        'data/1001.xml',
        'data/1003.xml',
        'data/1004.xml',
        'data/1005.xml',
        'data/1006.xml',
        'data/1007.xml',
        'data/1008.xml',
        'data/1009.xml',
        'data/1010.xml',
        'data/1011.xml',
        'data/1012.xml',
        'data/2276.xml',
        'data/art_2.xml',
        'data/art_3.xml',
        'data/art_4.xml',
        'data/art_6.xml',
        'data/mag_media_uvt.xml',
        'data/l10n_latam.identification.type.csv',
        'data/account.account.tag.csv',
        'data/mag.media.lines.csv',
        'data/mag.media.lines.concepts.csv',
        'data/mag_media_defaults.xml',
        'data/mag_media_resolution_data.xml',
        'data/mag_media_ai_agent_data.xml',
        'data/mag_media_ai_cron.xml',
        # views
        'views/mag_media_views.xml',
        'views/mag_media_norm_views.xml',
        'views/mag_media_work_views.xml',
        'views/res_country_views.xml',
        'views/l10n_latam_identification_type_views.xml',
        'views/res_company_views.xml',
        # Asistente de IA
        'views/mag_media_ai_config_views.xml',
        'views/mag_media_ai_run_views.xml',
        'views/mag_media_ai_views.xml',
        'views/mag_media_ai_menus.xml',
    ],
}
