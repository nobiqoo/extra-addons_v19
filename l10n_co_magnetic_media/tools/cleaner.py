# -*- coding: utf-8 -*-
"""Limpieza y validación de los datos de medios magnéticos.

Python puro (sin dependencias de Odoo) para poder probarlo de forma aislada
y reutilizarlo en Odoo 18, 19 y 20.

Uso:
    rows, alerts, changes = clean_rows(rows, specs)

- rows: lista de dicts (salida de cr.dictfetchall()).
- specs: dict {nombre_columna: {'col_type', 'size', 'required', 'clean'}}.
  Si una columna no tiene especificación, el tipo se deduce del encabezado.
"""

import re
import unicodedata

# Tipos de columna
ID = 'id'
DOC_TYPE = 'doc_type'
NAME = 'name'
ADDRESS = 'address'
CODE = 'code'
TEXT = 'text'
AMOUNT = 'amount'
EMAIL = 'email'
PHONE = 'phone'
OTHER = 'other'

COL_TYPES = [
    (ID, 'Identificación'),
    (DOC_TYPE, 'Tipo de documento'),
    (NAME, 'Nombre / apellido / razón social'),
    (ADDRESS, 'Dirección'),
    (CODE, 'Código (departamento, municipio, país, concepto)'),
    (EMAIL, 'Correo electrónico'),
    (PHONE, 'Teléfono'),
    (TEXT, 'Texto'),
    (AMOUNT, 'Valor'),
    (OTHER, 'Otro (no se limpia)'),
]

# Caracteres permitidos además de A-Z, 0-9, Ñ y espacio
ALLOWED_EXTRA = {
    NAME: '&.-',
    ADDRESS: '#-./',
    TEXT: '&.-#/',
}

# Tipos de documento DIAN que solo admiten dígitos
NUMERIC_DOC_TYPES = {'11', '12', '13', '31'}
NIT_DOC_TYPE = '31'
CC_DOC_TYPE = '13'
COLOMBIA_CODE = '169'

# Rellenado con ceros a la izquierda para códigos conocidos
CODE_PAD = {
    'departamento': 2,
    'municipio': 3,
    'pais': 3,
    'país': 3,
}


def _norm_header(header):
    return _strip_accents(str(header or '')).lower()


def guess_col_type(header):
    """Deduce el tipo de una columna a partir de su encabezado."""
    h = _norm_header(header)
    if 'email' in h or 'correo' in h:
        return EMAIL
    if 'telefono' in h or 'celular' in h:
        return PHONE
    if 'tipo' in h and 'documento' in h:
        return DOC_TYPE
    if 'identificacion' in h or h in ('nit', 'numero de documento') or 'nit ' in h:
        return ID
    if 'direccion' in h:
        return ADDRESS
    if 'apellido' in h or 'nombre' in h or 'razon social' in h:
        return NAME
    if 'codigo' in h or 'departamento' in h or 'municipio' in h or 'pais' in h or h == 'concepto':
        return CODE
    if 'entidad informante' in h:
        return CODE
    return None  # se decide por el valor (numérico => AMOUNT, texto => TEXT)


def _strip_accents(value):
    """Quita tildes y diéresis pero conserva la Ñ."""
    out = []
    for ch in value:
        if ch in 'ñÑ':
            out.append(ch)
            continue
        decomposed = unicodedata.normalize('NFKD', ch)
        out.append(''.join(c for c in decomposed if not unicodedata.combining(c)))
    return ''.join(out)


def clean_text(value, col_type=TEXT):
    """Mayúsculas, sin tildes, sin caracteres especiales, sin dobles espacios."""
    if value is None:
        return None
    text = _strip_accents(str(value)).upper()
    allowed = ALLOWED_EXTRA.get(col_type, ALLOWED_EXTRA[TEXT])
    text = ''.join(
        ch if (ch.isascii() and ch.isalnum()) or ch == 'Ñ' or ch in allowed else ' '
        for ch in text
    )
    text = re.sub(r'\s+', ' ', text).strip()
    # Signos sueltos al inicio o al final ("- CALLE 10 -")
    text = text.strip(' .-/&#')
    return text


def clean_id(value, doc_type=None):
    """Número de identificación: sin puntos, espacios ni dígito de verificación."""
    if value is None:
        return None
    raw = str(value).strip().upper()
    doc_type = str(doc_type or '').strip()
    if doc_type == NIT_DOC_TYPE:
        # 900.123.456-7 => 900123456
        raw = re.sub(r'-\s*\d\s*$', '', raw)
    if doc_type in NUMERIC_DOC_TYPES:
        return re.sub(r'\D', '', raw)
    # Pasaporte, extranjería, NIT de otro país: alfanumérico
    return re.sub(r'[^A-Z0-9]', '', _strip_accents(raw))


def clean_email(value):
    if value is None:
        return None
    text = re.sub(r'\s+', '', _strip_accents(str(value))).lower().replace('ñ', 'n')
    return text or None


def is_valid_email(value):
    return bool(re.fullmatch(r'[a-z0-9._%+\-]+@[a-z0-9.\-]+\.[a-z]{2,}', value or ''))


def clean_phone(value):
    if value is None:
        return None
    digits = re.sub(r'\D', '', str(value))
    if digits.startswith('57') and len(digits) == 12:  # +57 3001234567
        digits = digits[2:]
    return digits or None


def clean_code(value, header=''):
    if value is None:
        return None
    text = re.sub(r'\s+', '', str(value))
    if text.endswith('.0') and text[:-2].isdigit():
        text = text[:-2]
    h = _norm_header(header)
    if 'dane' in h and 'municipio' in h and text.isdigit():
        return text.zfill(5)  # codificación DANE completa: 11001, 05001
    for key, width in CODE_PAD.items():
        if _strip_accents(key) in h and text.isdigit():
            return text.zfill(width)
    return text


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) or (
        value.__class__.__name__ == 'Decimal')


def _find(headers, *keywords):
    """Primer encabezado que contiene todas las palabras clave."""
    for h in headers:
        nh = _norm_header(h)
        if all(k in nh for k in keywords):
            return h
    return None


def clean_rows(rows, specs=None, max_changes=5000):
    """Limpia las filas y devuelve (filas_limpias, alertas, cambios).

    alertas: lista de dicts {fila, columna, valor, problema}
    cambios: lista de dicts {fila, columna, antes, despues}
    """
    specs = specs or {}
    if not rows:
        return rows, [], []
    headers = list(rows[0].keys())

    col_types = {}
    for h in headers:
        spec = specs.get(h) or {}
        col_types[h] = spec.get('col_type') or guess_col_type(h)

    doc_col = next((h for h in headers if col_types[h] == DOC_TYPE), None)
    country_col = _find(headers, 'pais')
    dept_col = _find(headers, 'departamento')
    mun_col = _find(headers, 'municipio')
    addr_col = next((h for h in headers if col_types[h] == ADDRESS), None)
    id_col = next((h for h in headers if col_types[h] == ID), None)
    last1_col = _find(headers, 'primer apellido')
    name1_col = _find(headers, 'primer nombre')
    company_col = (_find(headers, 'razon social') or
                   next((h for h in headers if _norm_header(h) == 'nombre informado'), None))

    cleaned, alerts, changes = [], [], []

    def alert(i, col, val, msg):
        alerts.append({'fila': i, 'columna': col or '', 'valor': '' if val is None else str(val),
                       'problema': msg})

    for i, row in enumerate(rows, start=2):  # fila 1 = encabezados en el Excel
        new = dict(row)
        doc_type = str(row.get(doc_col) or '').strip() if doc_col else ''
        for h in headers:
            spec = specs.get(h) or {}
            if spec.get('clean') is False:
                continue
            value = row[h]
            ctype = col_types[h]
            if ctype is None:
                ctype = AMOUNT if _is_number(value) else TEXT
            if ctype in (AMOUNT, OTHER) or value is None:
                new_value = value
            elif ctype == ID:
                new_value = clean_id(value, doc_type)
            elif ctype in (CODE, DOC_TYPE):
                new_value = clean_code(value, h)
            elif ctype == EMAIL:
                new_value = clean_email(value)
                if new_value and not is_valid_email(new_value):
                    alert(i, h, value, 'Correo electrónico con formato inválido')
            elif ctype == PHONE:
                new_value = clean_phone(value)
            else:
                new_value = clean_text(value, ctype)
                if new_value == '':
                    new_value = None

            size = spec.get('size') or 0
            if size and isinstance(new_value, str) and len(new_value) > size:
                alert(i, h, new_value, 'Supera la longitud máxima (%s); se recortó' % size)
                new_value = new_value[:size].rstrip()

            if spec.get('required') and new_value in (None, ''):
                alert(i, h, value, 'Campo obligatorio vacío')

            if ctype == AMOUNT and _is_number(value) and value < 0:
                alert(i, h, value, 'Valor negativo: revisar naturaleza de la cuenta o notas crédito')

            if new_value != value and len(changes) < max_changes:
                changes.append({'fila': i, 'columna': h, 'antes': value, 'despues': new_value})
            new[h] = new_value

        _row_checks(i, new, doc_type, alert, doc_col, id_col, country_col, dept_col, mun_col,
                    addr_col, last1_col, name1_col, company_col)
        cleaned.append(new)

    return cleaned, alerts, changes


def _row_checks(i, row, doc_type, alert, doc_col, id_col, country_col, dept_col, mun_col,
                addr_col, last1_col, name1_col, company_col):
    ident = row.get(id_col) if id_col else None
    if ident == '222222222':
        return  # cuantías menores
    if id_col and not ident:
        alert(i, id_col, ident, 'Tercero sin número de identificación')
    if doc_col and not doc_type:
        alert(i, doc_col, None, 'Tercero sin tipo de documento')
    if id_col and ident and doc_type in NUMERIC_DOC_TYPES and not str(ident).isdigit():
        alert(i, id_col, ident, 'Identificación con caracteres no numéricos para el tipo %s' % doc_type)
    if doc_type == CC_DOC_TYPE:
        if last1_col and not row.get(last1_col):
            alert(i, last1_col, None, 'Persona natural sin primer apellido')
        if name1_col and not row.get(name1_col):
            alert(i, name1_col, None, 'Persona natural sin primer nombre')
    if doc_type == NIT_DOC_TYPE and company_col and not row.get(company_col):
        alert(i, company_col, None, 'Persona jurídica sin razón social')
    if (company_col and row.get(company_col) and last1_col and row.get(last1_col)):
        alert(i, company_col, row.get(company_col),
              'Tiene razón social y también apellidos/nombres: dejar solo uno')
    country = str(row.get(country_col) or '') if country_col else ''
    if country in ('', COLOMBIA_CODE):
        if dept_col and not row.get(dept_col):
            alert(i, dept_col, None, 'Tercero en Colombia sin código de departamento')
        if mun_col and not row.get(mun_col):
            alert(i, mun_col, None, 'Tercero en Colombia sin código de municipio')
    if country_col and not country:
        alert(i, country_col, None, 'Tercero sin código de país')
    if addr_col and not row.get(addr_col):
        alert(i, addr_col, None, 'Tercero sin dirección')

