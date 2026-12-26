{
    'name': 'Sale Seller',
    'version': '19.0.1.0.0',
    'summary': """
        Creation of seller field for My Home  .\n
    """,
    'description': """
        - Seller relational field for My Home.
    """,
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OPL-1',
    'category': 'Inventory/Sale',
    'depends': ['sale'],
    'data': [
        'views/sale_order_views.xml',
        'views/account_move_views.xml',
        'security/ir.model.access.csv',
    ],
    'installable': True,
}
