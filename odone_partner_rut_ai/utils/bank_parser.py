# -*- coding: utf-8 -*-
"""
Reader of bank certificates (certificación bancaria).

Every bank prints its own certificate, so there are no positions to rely on: the text
of the PDF is read with patterns, and what they cannot find is left empty for the AI.
"""
import io
import re
import unicodedata

from odoo.tools.pdf import PdfReaderBase

KEYS = ['bank_name', 'account_type', 'account_number', 'holder_name', 'holder_id', 'certificate_date']
REQUIRED_KEYS = ['account_type', 'account_number', 'holder_id']
MONTHS = {
    'enero': 1, 'febrero': 2, 'marzo': 3, 'abril': 4, 'mayo': 5, 'junio': 6, 'julio': 7, 'agosto': 8,
    'septiembre': 9, 'setiembre': 9, 'octubre': 10, 'noviembre': 11, 'diciembre': 12,
}
ACCOUNT_RE = re.compile(
    r'cuenta\s+(?:de\s+)?(ahorros?|corriente)\b[^\d]{0,60}?(\d[\d \.\-]{4,28}\d)', re.I)
HOLDER_ID_RE = re.compile(
    r'(?:\bnit\b|\bc\.?\s?c\.?(?=[\s:\d])|c[eé]dula(?:\s+de\s+ciudadan[ií]a)?|identificad[oa]\s+con[^\d]{0,30})'
    r'[^\d]{0,25}(\d[\d\.\s]{4,14}\d)(?:\s*-\s*(\d))?', re.I)
LONG_DATE_RE = re.compile(r'(\d{1,2})\s+(?:dias?\s+del?\s+mes\s+)?de\s+(%s)\s+(?:de|del)\s+(\d{4})' % '|'.join(MONTHS), re.I)
SHORT_DATE_RE = re.compile(r'\b(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})\b|\b(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})\b')


def plain(text):
    return unicodedata.normalize('NFKD', text or '').encode('ascii', 'ignore').decode().lower()


def extract_text(data):
    """Text of all the pages of a PDF; empty for scans."""
    try:
        reader = PdfReaderBase(io.BytesIO(data), strict=False)
        return '\n'.join((page.extract_text() or '') for page in reader.pages)
    except Exception:  # noqa: BLE001 - an unreadable PDF goes to the AI
        return ''


def _date(text):
    match = LONG_DATE_RE.search(plain(text))
    if match:
        day, month, year = match.groups()
        return '%s-%02d-%02d' % (year, MONTHS[month], int(day))
    match = SHORT_DATE_RE.search(text)
    if match:
        if match.group(1):
            day, month, year = match.group(1), match.group(2), match.group(3)
        else:
            year, month, day = match.group(4), match.group(5), match.group(6)
        if 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
            return '%s-%02d-%02d' % (year, int(month), int(day))
    return ''


def parse_text(text, bank_names=()):
    """Values of the certificate found in ``text``; ``bank_names`` are the banks of Odoo to look for."""
    values = dict.fromkeys(KEYS, '')
    if not text:
        return values
    flat = re.sub(r'\s+', ' ', text)
    match = ACCOUNT_RE.search(flat)
    if match:
        values['account_type'] = 'current' if plain(match.group(1)).startswith('corriente') else 'saving'
        values['account_number'] = re.sub(r'\D', '', match.group(2))
    match = HOLDER_ID_RE.search(flat)
    if match:
        values['holder_id'] = re.sub(r'\D', '', match.group(1))
    lowered = plain(flat)
    # The longest name first: "Banco de Bogotá" before "Bogotá"
    for name in sorted(bank_names, key=len, reverse=True):
        if name and plain(name) in lowered:
            values['bank_name'] = name
            break
    values['certificate_date'] = _date(flat)
    return values


def missing_keys(values):
    return [key for key in REQUIRED_KEYS if not values.get(key)]
