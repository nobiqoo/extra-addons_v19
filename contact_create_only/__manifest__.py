{
    'name': 'Contact Create Only',
    'summary': 'Permiso para crear contactos pero restringe su edición posterior',
    'description': '''
        Este módulo permite que ciertos usuarios puedan crear contactos
        (res.partner) pero no editarlos posteriormente.

        Funcionalidad:
        - Permite creación de contactos
        - Bloquea edición manual después de crear
        - Permite writes internos necesarios para el funcionamiento de Odoo
        - Evita errores por computes al crear registros

        Ideal para controlar roles operativos donde solo se permite registrar información.
    ''',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co',
    'category': 'Contacts',
    'version': '19.0.1.0.0',
    'license': 'OPL-1',
    'depends': [
        'base',
        'contacts',
    ],
    'data': [
        'security/contact_create_only_groups.xml',
        'security/ir.model.access.csv',
    ],
    'installable': True,
    'application': False,
    'auto_install': False,
}