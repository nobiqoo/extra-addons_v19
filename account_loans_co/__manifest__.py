# -*- coding: utf-8 -*-
{
    'name': 'Préstamos bancarios Colombia',
    'summary': 'Manejo de créditos bancarios en el módulo de Préstamos: entidad, desembolso, '
               'conceptos de cobro, causación por cuota, ajustes y migración',
    'description': """
Préstamos bancarios (Colombia)
==============================
- Entidad financiera como tercero en todos los asientos del préstamo.
- Causación del desembolso con ventana de descuentos.
- Catálogo de conceptos de cobro bancario y conceptos por crédito.
- Plan de amortización editable con recálculo y causación cuota a cuota
  contra una cuenta por pagar al banco.
- Ajustar amortización: abono extraordinario, liquidación anticipada y
  reestructuración.
- Migración de créditos vigentes.
    """,
    'version': '19.0.1.0.0',
    'category': 'Accounting/Accounting',
    'author': 'OdOne S.A.S.',
    'website': 'https://www.odone.com.co/',
    'license': 'OEEL-1',
    'depends': ['account_loans'],
    'data': [
        'security/ir.model.access.csv',
        'security/account_loans_co_security.xml',
        'wizard/loan_disbursement_wizard_views.xml',
        'wizard/loan_installment_post_wizard_views.xml',
        'wizard/loan_adjust_wizard_views.xml',
        'views/account_loan_charge_type_views.xml',
        'views/account_loan_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'account_loans_co/static/src/**/*',
        ],
    },
    'installable': True,
    'application': False,
}
