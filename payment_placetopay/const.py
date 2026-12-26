# -*- coding: utf-8 -*-

# Production and test (sandbox) base URLs of the PlacetoPay Checkout API.
API_URL_PROD = 'https://checkout.placetopay.com'
API_URL_TEST = 'https://checkout-test.placetopay.com'

PAYMENT_RETURN_ROUTE = '/payment/placetopay/return'
WEBHOOK_ROUTE = '/payment/placetopay/webhook'

# Currency codes of the currencies supported by PlacetoPay in ISO 4217 format.
# See https://docs.placetopay.dev/checkout/tax-details. Last seen online: 2025-09-23.
SUPPORTED_CURRENCIES = [
    'CLP',  # Chilean Peso
    'COP',  # Colombian Peso
    'USD',  # US Dollars
]

# Number of decimals PlacetoPay expects for each supported currency.
CURRENCY_DECIMALS = {
    'COP': 2,
    'USD': 2,
    'CLP': 0,
}

# The codes of the payment methods to activate when PlacetoPay is activated.
DEFAULT_PAYMENT_METHODS_CODES = [
    # Primary payment methods.
    'card',
    'pse',
    # Brand payment methods.
    'visa',
    'mastercard',
    'argencard',
    'cencosud',
    'cordobesa',
    'codensa',
    'lider',
    'magna',
    'naranja',
    'nativa',
    'oca',
    'presto',
    'tarjeta_mercadopago',
    'shopping',
    'elo',
    'hipercard',
]

# Mapping of Odoo payment method codes to PlacetoPay payment method codes.
PAYMENT_METHODS_MAPPING = {
    'card': 'visa',
    'paypal': 'paypal',
    'pse': 'pse',
}

# Mapping of transaction states to PlacetoPay session statuses.
# See https://docs.placetopay.dev/checkout/api/reference/session#query-a-session
TRANSACTION_STATUS_MAPPING = {
    'pending': ('PENDING', 'APPROVED_PARTIAL'),
    'done': ('APPROVED',),
    'canceled': ('REJECTED', 'FAILED'),
    'error': ('PARTIAL_EXPIRED',),
}

# Mapping of DIAN identification type codes to PlacetoPay document types.
# See https://docs.placetopay.dev/checkout/document-types. Last seen online: 2025-09-23.
IDENTIFICATION_TYPE_MAPPING = {
    '13': 'CC',     # Cédula de ciudadanía
    '22': 'CE',     # Cédula de extranjería
    '12': 'TI',     # Tarjeta de identidad
    '31': 'NIT',    # Número de identificación tributaria
    '41': 'PPN',    # Pasaporte
}
