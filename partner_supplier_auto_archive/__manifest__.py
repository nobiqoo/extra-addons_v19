# -*- coding: utf-8 -*-
{
    'name': 'Archivado automático de proveedores inactivos',
    'summary': '''
        Archiva automáticamente los contactos de proveedores sin facturas
        de proveedor dentro de un periodo configurable.
    ''',
    'description': '''
        - Parámetros por compañía en Contabilidad › Configuración › Ajustes.
        - Acción planificada diaria y ejecución manual desde Ajustes.
        - Modo simulación con listado de candidatos.
        - Mensaje de trazabilidad en el chatter del contacto archivado.
        - Registro de ejecuciones (evaluados, archivados, errores).
        - Marca "No archivar" temporal al reactivar un contacto.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'category': 'Accounting/Accounting',
    'license': 'OPL-1',
    'version': '19.0.1.0.0',
    'depends': [
        'account',
        'purchase',
        'mail',
    ],
    'data': [
        'security/ir.model.access.csv',
        'data/ir_cron_data.xml',
        'views/supplier_archive_log_views.xml',
        'views/res_config_settings_views.xml',
        'views/res_partner_views.xml',
    ],
    'installable': True,
    'application': False,
}
