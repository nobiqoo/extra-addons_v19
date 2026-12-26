# -*- coding: utf-8 -*-
"""Reading of the Excel files: sheets and headers are detected by name, columns in any order."""
import base64
import io

from odoo import _
from odoo.exceptions import UserError

from ..models.fs_tools import normalize_header

HEADER_SCAN_ROWS = 30


def load_workbook(data):
    try:
        import openpyxl  # noqa: PLC0415
    except ImportError as e:
        raise UserError(_("Falta la librería openpyxl en el servidor.")) from e
    try:
        return openpyxl.load_workbook(io.BytesIO(base64.b64decode(data)), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise UserError(_("El archivo no es un Excel válido (.xlsx): %s", e)) from e


def find_sheet(workbook, names):
    """First sheet whose normalized name is one of ``names`` (or starts with it)."""
    wanted = [normalize_header(name) for name in names]
    for sheet in workbook.worksheets:
        title = normalize_header(sheet.title)
        if title in wanted:
            return sheet
    for sheet in workbook.worksheets:
        title = normalize_header(sheet.title)
        if any(title.startswith(name) for name in wanted):
            return sheet
    return None


def match_column(header, aliases):
    """Index of the first header cell equal to an alias; then the first one that starts with it."""
    for alias in aliases:
        for index, cell in enumerate(header):
            if cell == alias:
                return index
    for alias in aliases:
        for index, cell in enumerate(header):
            if cell and cell.startswith(alias):
                return index
    return None


def read_table(sheet, columns, required):
    """Rows of a sheet as dicts. ``columns`` maps a key to its aliases; the header is the first
    row (within the first rows) that has all the ``required`` keys. Return (rows, positions) or
    (None, None) when no header is found."""
    rows = sheet.iter_rows(values_only=True)
    positions = None
    for __ in range(HEADER_SCAN_ROWS):
        try:
            row = next(rows)
        except StopIteration:
            return None, None
        header = [normalize_header(cell) for cell in row]
        found = {key: match_column(header, aliases) for key, aliases in columns.items()}
        if all(found.get(key) is not None for key in required):
            positions = {key: index for key, index in found.items() if index is not None}
            break
    if positions is None:
        return None, None
    result = []
    for row in rows:
        if not row or all(cell in (None, '') for cell in row):
            continue
        result.append({key: row[index] if index < len(row) else None for key, index in positions.items()})
    return result, positions
