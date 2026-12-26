# -*- coding: utf-8 -*-
"""Motor genérico de medios magnéticos: arma las filas del formato a partir de
la especificación de columnas, sin SQL escrito a mano por formato.

Python puro (sin Odoo) para poder probarlo aislado y reutilizarlo en 18, 19 y 20.

Entradas:
- aggregates: lista de dicts {concept, key, partner_id, amount, account_id}
  (una fila por concepto, columna, tercero y cuenta, ya con signo de naturaleza).
- columns: lista ordenada de dicts {name, source, amount_key, constant_value,
  value_map, role, threshold_base, rounding}.
- partners: {partner_id: {doc_type, vat, dv, lastname1, lastname2, name1, name2,
  name, address, state_code, city_code, country_code, email, phone}}.
- options: {threshold, negative_policy, year, minor_partner, accounts}.

Salida: (filas, alertas). Las alertas usan el mismo formato del limpiador
(fila, columna, valor, problema) para ir a la hoja Alertas.
"""

from collections import OrderedDict, defaultdict

MINOR_VAT = '222222222'
MINOR_DOC_TYPE = '43'
MINOR_NAME = 'CUANTIAS MENORES'

# Origen de cada columna
SOURCES = [
    ('concept', 'Concepto'),
    ('doc_type', 'Tipo de documento'),
    ('vat', 'Número de identificación'),
    ('dv', 'Dígito de verificación'),
    ('lastname1', 'Primer apellido'),
    ('lastname2', 'Segundo apellido'),
    ('name1', 'Primer nombre'),
    ('name2', 'Segundo nombre'),
    ('company_name', 'Razón social (vacía si es persona natural)'),
    ('full_name', 'Nombre completo o razón social'),
    ('address', 'Dirección'),
    ('state_code', 'Código departamento'),
    ('city_code', 'Código municipio (3 dígitos)'),
    ('city_code_dane', 'Código municipio DANE (5 dígitos)'),
    ('country_code', 'Código país'),
    ('email', 'Correo electrónico'),
    ('phone', 'Teléfono'),
    ('year', 'Año gravable'),
    ('constant', 'Valor fijo'),
    ('amount', 'Valor (columna de conceptos)'),
]
PARTNER_SOURCES = {
    'doc_type', 'vat', 'dv', 'lastname1', 'lastname2', 'name1', 'name2', 'company_name',
    'full_name', 'address', 'state_code', 'city_code', 'city_code_dane', 'country_code',
    'email', 'phone',
}

ROLES = [
    ('payment', 'Pago o abono / base'),
    ('withholding', 'Retención'),
    ('tax', 'Impuesto'),
    ('other', 'Otro'),
]

ROUNDINGS = [
    ('none', 'Sin redondeo'),
    ('unit', 'Al peso'),
    ('tens', 'A la decena'),
    ('thousands', 'Al millar'),
]

NEGATIVE_POLICIES = [
    ('alert_abs', 'Alertar y reportar en valor absoluto'),
    ('alert_keep', 'Alertar y dejar el signo'),
    ('alert_zero', 'Alertar y reportar en cero'),
]


def round_amount(value, rounding='unit'):
    if value is None:
        return None
    if rounding == 'none':
        return value
    step = {'unit': 1, 'tens': 10, 'thousands': 1000}.get(rounding, 1)
    # Redondeo comercial (0.5 hacia arriba), no el bancario de round()
    sign = -1 if value < 0 else 1
    return sign * int(abs(value) / step + 0.5) * step


def _apply_map(value, value_map):
    """value_map: '50:42,31:31' -> reemplaza valores exactos."""
    if not value_map or value is None:
        return value
    pairs = {}
    for chunk in str(value_map).split(','):
        if ':' in chunk:
            old, new = chunk.split(':', 1)
            pairs[old.strip()] = new.strip()
    return pairs.get(str(value).strip(), value)


def partner_value(source, partner):
    partner = partner or {}
    natural = any((partner.get(k) or '').strip() for k in ('lastname1', 'lastname2', 'name1', 'name2'))
    if source == 'company_name':
        return None if natural else partner.get('name')
    if source == 'full_name':
        if natural:
            parts = [partner.get(k) for k in ('name1', 'name2', 'lastname1', 'lastname2')]
            return ' '.join(p.strip() for p in parts if p and p.strip())
        return partner.get('name')
    if source == 'city_code':
        code = partner.get('city_code_dane') or ''
        return code[2:] if len(code) == 5 else (code or None)
    return partner.get(source)


def build_rows(aggregates, columns, partners, options=None):
    options = options or {}
    threshold = float(options.get('threshold') or 0.0)
    policy = options.get('negative_policy') or 'alert_abs'
    year = options.get('year')
    minor_partner = {k: (options.get('minor_partner') or {}).get(k)
                     for k in ('address', 'state_code', 'city_code_dane', 'country_code')}
    accounts = options.get('accounts') or {}
    alerts = []

    amount_cols = [c for c in columns if c.get('source') == 'amount']
    keys = {c.get('amount_key') for c in amount_cols}
    has_concept = any(c.get('source') == 'concept' for c in columns)
    threshold_keys = {c.get('amount_key') for c in amount_cols if c.get('threshold_base')} or keys

    # 1. Totales por (concepto, tercero) y columna; detalle por cuenta para alertas
    groups = OrderedDict()
    detail = defaultdict(float)
    for agg in aggregates:
        if agg.get('key') not in keys:
            continue
        concept = agg.get('concept') if has_concept else ''
        gkey = (concept, agg.get('partner_id'))
        groups.setdefault(gkey, defaultdict(float))[agg['key']] += agg.get('amount') or 0.0
        detail[(gkey, agg['key'], agg.get('account_id'))] += agg.get('amount') or 0.0

    def account_label(account_id):
        return accounts.get(account_id) or str(account_id or '')

    # 2. Signo contrario a la naturaleza: alerta (nunca se oculta en silencio)
    negatives = defaultdict(list)
    for (gkey, key, account_id), amount in detail.items():
        if amount < 0:
            negatives[(gkey, key)].append((account_id, amount))

    # 3. Detalle o cuantías menores, por concepto y por tercero
    detail_rows, minor = [], OrderedDict()
    for gkey, values in groups.items():
        if not any(round(v, 2) for v in values.values()):
            continue
        base = abs(sum(values.get(k, 0.0) for k in threshold_keys))
        partner_id = gkey[1]
        if threshold and (base < threshold or not partner_id):
            bucket = minor.setdefault(gkey[0], defaultdict(float))
            for k, v in values.items():
                bucket[k] += v
            if not partner_id:
                alerts.append({'fila': '', 'columna': '', 'valor': round(sum(values.values()), 2),
                               'problema': 'Movimientos sin tercero en el concepto %s: van a cuantías menores'
                                           % (gkey[0] or '-')})
        else:
            detail_rows.append((gkey, values))
            if not partner_id:
                alerts.append({'fila': '', 'columna': '', 'valor': round(sum(values.values()), 2),
                               'problema': 'Movimientos sin tercero en el concepto %s' % (gkey[0] or '-')})

    rows = []

    def make_row(gkey, values, partner):
        row = OrderedDict()
        for col in columns:
            src = col.get('source')
            if src == 'concept':
                value = gkey[0]
            elif src == 'year':
                value = year
            elif src == 'constant':
                value = col.get('constant_value')
            elif src == 'amount':
                value = values.get(col.get('amount_key'), 0.0)
                if value < 0:
                    if policy == 'alert_abs':
                        value = abs(value)
                    elif policy == 'alert_zero':
                        value = 0.0
                value = round_amount(value, col.get('rounding') or 'unit')
            elif src in PARTNER_SOURCES:
                value = partner_value(src, partner)
            else:
                value = None
            if src != 'amount':
                value = _apply_map(value, col.get('value_map'))
            row[col['name']] = value
        return row

    for gkey, values in detail_rows:
        rows.append(make_row(gkey, values, partners.get(gkey[1])))
        excel_row = len(rows) + 1
        for key in values:
            for account_id, amount in negatives.get((gkey, key), []):
                col_name = next((c['name'] for c in amount_cols if c.get('amount_key') == key), key)
                alerts.append({
                    'fila': excel_row, 'columna': col_name, 'valor': round(amount, 2),
                    'problema': 'Signo contrario a la naturaleza de la cuenta %s (%s)' % (
                        account_label(account_id), dict(NEGATIVE_POLICIES).get(policy))})

    # Cuantías menores: 43 / 222222222 / CUANTIAS MENORES con la dirección del informante
    minor_partner = dict(minor_partner, doc_type=MINOR_DOC_TYPE, vat=MINOR_VAT, name=MINOR_NAME)
    for concept, values in minor.items():
        if not any(round(v, 2) for v in values.values()):
            continue
        rows.append(make_row((concept, None), values, minor_partner))
        for key, value in values.items():
            if value < 0:
                col_name = next((c['name'] for c in amount_cols if c.get('amount_key') == key), key)
                alerts.append({'fila': len(rows) + 1, 'columna': col_name, 'valor': round(value, 2),
                               'problema': 'Cuantías menores con saldo negativo en el concepto %s' % concept})
    return rows, alerts


def withholding_without_payment(rows, columns):
    """Filas con retención y sin pago o abono (en el mismo concepto y tercero)."""
    pay = [c['name'] for c in columns if c.get('source') == 'amount' and c.get('role') == 'payment']
    ret = [c['name'] for c in columns if c.get('source') == 'amount' and c.get('role') == 'withholding']
    alerts = []
    if not pay or not ret:
        return alerts
    for i, row in enumerate(rows, start=2):
        if any(row.get(c) for c in ret) and not any(row.get(c) for c in pay):
            alerts.append({'fila': i, 'columna': ', '.join(ret), 'valor': sum(row.get(c) or 0 for c in ret),
                           'problema': 'Retención sin pago o abono en cuenta en la misma fila'})
    return alerts


def guess_source(header, letters_by_name=None, free_letters=None):
    """Deduce (origen, letra) de una columna a partir de su encabezado.

    letters_by_name: {nombre normalizado de la columna de conceptos: letra}
    free_letters: letras de valor aún sin asignar, en orden (para asignar por posición).
    """
    from .spec_diff import norm
    h = norm(header)
    rules = [
        ('concept', lambda: h.startswith('concepto') and 'valor' not in h and 'pago' not in h),
        ('doc_type', lambda: 'tipo' in h and 'documento' in h),
        ('dv', lambda: h in ('dv', 'digito de verificacion') or h.startswith('dv ')),
        ('vat', lambda: 'identificacion' in h or 'numero de documento' in h or h == 'nit'),
        ('lastname1', lambda: 'primer apellido' in h),
        ('lastname2', lambda: 'segundo apellido' in h),
        ('name1', lambda: 'primer nombre' in h),
        ('name2', lambda: 'segundo nombre' in h),
        ('full_name', lambda: 'nombres y apellidos' in h),
        ('company_name', lambda: 'razon social' in h or h == 'nombre informado'),
        ('address', lambda: 'direccion' in h),
        ('city_code_dane', lambda: 'municipio' in h and 'dane' in h),
        ('state_code', lambda: 'departamento' in h),
        ('city_code', lambda: 'municipio' in h),
        ('country_code', lambda: 'pais' in h),
        ('email', lambda: 'email' in h or 'correo' in h),
        ('phone', lambda: 'telefono' in h),
        ('year', lambda: h in ('vigencia', 'ano', 'año gravable', 'ano gravable')),
    ]
    for source, test in rules:
        if test():
            return source, False
    from .spec_diff import similarity
    letter = False
    exact = {norm(name): key for name, key in (letters_by_name or {}).items()}
    if h in exact:
        letter = exact[h]
    else:
        scored = sorted(((similarity(name, header), key) for name, key in (letters_by_name or {}).items()),
                        reverse=True)
        if scored and scored[0][0] >= 0.8:
            letter = scored[0][1]
    if not letter and free_letters:
        letter = free_letters.pop(0)
    return 'amount', letter


def guess_role(header):
    from .spec_diff import norm
    h = norm(header)
    if 'retencion' in h or 'rete ' in h or h.startswith('monto rete'):
        return 'withholding'
    if 'devolucion' in h or 'rebaja' in h or 'descuento' in h:
        return 'other'
    if 'iva' in h or 'impuesto' in h:
        return 'tax'
    if 'pago' in h or 'abono' in h or 'saldo' in h or 'ingreso' in h or 'valor' in h or 'base' in h:
        return 'payment'
    return 'other'
