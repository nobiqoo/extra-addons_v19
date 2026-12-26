"""Read bounded spreadsheets into typed, dashboard-owned reference tables."""
import base64
import binascii
import csv
import io
import math
import re
import unicodedata
import zipfile
import zlib
from datetime import date, datetime, time
from pathlib import PurePath
from xml.etree import ElementTree

from odoo import api, models, _
from odoo.exceptions import ValidationError

from .bi_reference import MAX_ROWS


MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_UNZIP_BYTES = 32 * 1024 * 1024
MAX_ZIP_MEMBERS = 256
MAX_COLUMNS = 20
MAX_GRID_ROWS = 10_000
PREVIEW_ROWS = 5


def _decode_upload(encoded, filename):
    if not isinstance(filename, str) or len(filename) > 255 or not filename.strip():
        raise ValidationError(_('Indique el nombre del archivo a importar.'))
    name = PurePath(filename.replace('\\', '/')).name
    extension = PurePath(name).suffix.lower()
    if extension not in {'.csv', '.xlsx'}:
        raise ValidationError(_('Seleccione un archivo CSV o XLSX.'))
    if not isinstance(encoded, str) or not encoded:
        raise ValidationError(_('Seleccione un archivo con datos.'))
    if encoded.startswith('data:'):
        header, separator, encoded = encoded.partition(',')
        if not separator or not header.endswith(';base64'):
            raise ValidationError(_('El archivo no se recibió correctamente.'))
    if len(encoded) > (MAX_FILE_BYTES + 2) // 3 * 4:
        raise ValidationError(_('El archivo admite hasta 5 MiB.'))
    try:
        contents = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as error:
        raise ValidationError(_('El archivo no se recibió correctamente.')) from error
    if not contents or len(contents) > MAX_FILE_BYTES:
        raise ValidationError(_('Seleccione un archivo con datos de hasta 5 MiB.'))
    return contents, PurePath(name).stem.strip()[:100], extension


def _csv_rows(contents):
    try:
        document = contents.decode('utf-8-sig')
    except UnicodeDecodeError:
        try:
            document = contents.decode('cp1252')
        except UnicodeDecodeError as error:
            raise ValidationError(_('Guarde el archivo CSV con codificación UTF-8.')) from error
    if '\0' in document:
        raise ValidationError(_('El archivo CSV contiene caracteres no válidos.'))
    lines = document.splitlines(keepends=True)
    if lines and re.fullmatch(r'sep=[;,\t]\s*', lines[0], flags=re.IGNORECASE):
        delimiter, document = lines[0][4], ''.join(lines[1:])
    else:
        sample = ''.join(line for line in lines[:30] if line.strip())[:8192]
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=';,\t').delimiter
        except csv.Error:
            # An irregular row should not hide a separator evident in the header.
            header = next((line for line in lines if line.strip()), '')
            try:
                delimiter = csv.Sniffer().sniff(header, delimiters=';,\t').delimiter
            except csv.Error:
                delimiter = ','
    try:
        width = None
        for row in csv.reader(io.StringIO(document, newline=''), delimiter=delimiter, strict=True):
            if any(not _blank(value) for value in row):
                if width is None:
                    width = len(row)
                elif any(not _blank(value) for value in row[width:]):
                    raise ValidationError(_('El CSV tiene filas con más columnas que el encabezado. Revise sus separadores.'))
            yield row
    except csv.Error as error:
        raise ValidationError(_('Revise los separadores y las comillas del CSV.')) from error


def _validate_workbook_zip(contents):
    with zipfile.ZipFile(io.BytesIO(contents)) as archive:
        entries = archive.infolist()
        names = {item.filename for item in entries}
        if (len(entries) > MAX_ZIP_MEMBERS or len(names) != len(entries)
                or sum(item.file_size for item in entries) > MAX_UNZIP_BYTES):
            raise ValidationError(_('El contenido del XLSX supera los límites de importación.'))
        if '[Content_Types].xml' not in names:
            raise ValidationError(_('El archivo no tiene la estructura de un XLSX.'))
        for item in entries:
            name = item.filename.lower()
            if (item.flag_bits & 1 or '\\' in name or name.startswith('/') or '..' in name.split('/')
                    or 'vbaproject' in name or 'macrosheet' in name):
                raise ValidationError(_('No se admiten archivos cifrados, con macros o con rutas inválidas.'))
            data = archive.read(item).replace(b'\x00', b'')
            if re.search(rb'<!\s*(?:doctype|entity)', data, re.IGNORECASE):
                raise ValidationError(_('El XLSX contiene declaraciones XML no admitidas.'))
            if name == '[content_types].xml' and b'macroenabled' in data.lower():
                raise ValidationError(_('Guarde el archivo como XLSX sin macros.'))


def _worksheet_dimensions(worksheet):
    """Check actual stored cell coordinates instead of trusting declared dimensions."""
    from openpyxl.utils.cell import coordinate_to_tuple

    last_row = last_column = 0
    with worksheet._get_source() as stream:
        for _event, element in ElementTree.iterparse(stream, events=('end',)):
            kind = element.tag.rsplit('}', 1)[-1]
            if kind == 'c':
                data = {child.tag.rsplit('}', 1)[-1]: child for child in element}
                if 'f' in data and ('v' not in data or data['v'].text is None):
                    raise ValidationError(_('El XLSX contiene fórmulas sin resultado guardado. Guarde el libro recalculado o pegue los valores antes de importar.'))
                if 'v' in data or 'is' in data:
                    coordinate = element.get('r')
                    if not coordinate or not re.fullmatch(r'[A-Z]{1,3}[1-9]\d{0,6}', coordinate):
                        raise ValidationError(_('El XLSX contiene una posición de celda inválida.'))
                    row, column = coordinate_to_tuple(coordinate)
                    if column > MAX_COLUMNS or row > MAX_GRID_ROWS:
                        raise ValidationError(_('Importe hasta 20 columnas y mantenga los datos dentro de las primeras 10.000 filas.'))
                    last_row, last_column = max(last_row, row), max(last_column, column)
                element.clear()
            elif kind == 'row':
                element.clear()
    return last_row, last_column


def _worksheet_rows(worksheet, rows, columns):
    for cells in worksheet.iter_rows(max_row=rows, max_col=columns):
        values = []
        for cell in cells:
            value = cell.value
            if (type(value) in {int, float} and abs(value) <= 1e15 and value == int(value)
                    and re.fullmatch(r'0{2,20}', cell.number_format)):
                value = ('-' if value < 0 else '') + str(abs(int(value))).zfill(len(cell.number_format))
            values.append(value)
        yield values


def _xlsx_data(contents, sheet, inspect=False):
    try:
        from openpyxl import load_workbook
        from openpyxl.utils.exceptions import InvalidFileException
    except ImportError as error:
        raise ValidationError(_('El servidor necesita openpyxl para importar archivos XLSX.')) from error
    workbook = None
    try:
        _validate_workbook_zip(contents)
        workbook = load_workbook(io.BytesIO(contents), read_only=True, data_only=True, keep_links=False)
        sheets = [worksheet.title for worksheet in workbook.worksheets if worksheet.sheet_state == 'visible']
        if not sheets or sheet and sheet not in sheets:
            raise ValidationError(_('Seleccione una hoja visible del archivo.'))
        selected = sheet or sheets[0]
        worksheet = workbook[selected]
        try:
            rows, columns = _worksheet_dimensions(worksheet)
            data = _typed_data(_worksheet_rows(worksheet, rows, columns) if rows else [])
        except ValidationError as error:
            if not inspect or sheet or len(sheets) == 1:
                raise
            data = {'columns': [], 'rows': [], 'error': str(error)}
        return sheets, selected, data
    except (InvalidFileException, zipfile.BadZipFile, zlib.error, SyntaxError, KeyError, ValueError, OSError, RuntimeError) as error:
        raise ValidationError(_('No se pudo leer el XLSX. Vuelva a guardarlo como un libro sin macros.')) from error
    finally:
        if workbook is not None:
            workbook.close()


def _blank(value):
    return value is None or isinstance(value, str) and not value.strip()


def _as_bool(value):
    if type(value) is bool:
        return value
    if isinstance(value, str):
        return {'sí': True, 'si': True, 'true': True, 'verdadero': True,
                'no': False, 'false': False, 'falso': False}.get(value.strip().casefold())
    return None


def _as_date(value):
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time.min else None
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    value = value.strip()
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
            return date.fromisoformat(value).isoformat()
        if re.fullmatch(r'\d{1,2}/\d{1,2}/\d{4}', value):
            return datetime.strptime(value, '%d/%m/%Y').date().isoformat()
    except ValueError:
        pass
    return None


def _as_number(value):
    if type(value) in {int, float}:
        return value if abs(value) <= 1e15 else None
    if not isinstance(value, str):
        return None
    value = value.strip()
    if not re.fullmatch(r'[+-]?\d[\d.,]*', value) or re.match(r'[+-]?0\d', value):
        return None
    if ',' in value and '.' in value:
        separator = ',' if value.rfind(',') > value.rfind('.') else '.'
        grouping = '.' if separator == ',' else ','
        if not re.fullmatch(rf'[+-]?\d{{1,3}}(?:{re.escape(grouping)}\d{{3}})+{re.escape(separator)}\d+', value):
            return None
        value = value.replace(grouping, '').replace(separator, '.')
    elif ',' in value or '.' in value:
        separator = ',' if ',' in value else '.'
        if value.count(separator) > 1:
            if not re.fullmatch(rf'[+-]?\d{{1,3}}(?:{re.escape(separator)}\d{{3}})+', value):
                return None
            value = value.replace(separator, '')
        else:
            whole, decimals = value.split(separator)
            # A lone separator followed by three digits may mean either a
            # decimal or thousands. Keep that column as text to preserve it.
            if not decimals or len(decimals) == 3 and re.fullmatch(r'[+-]?[1-9]\d{0,2}', whole):
                return None
            value = whole + '.' + decimals
    if len(value) > 40:
        return None
    number = float(value) if '.' in value else int(value)
    return number if math.isfinite(number) and abs(number) <= 1e15 else None


def _as_text(value):
    if isinstance(value, datetime):
        return value.isoformat(sep=' ')
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def _typed_column(values):
    for kind, convert in [('boolean', _as_bool), ('date', _as_date), ('number', _as_number)]:
        converted = [None if _blank(value) else convert(value) for value in values]
        if any(item is not None for item in converted) and all(_blank(value) or item is not None for value, item in zip(values, converted)):
            if kind == 'number':
                kind = 'float' if any(type(item) is float for item in converted) else 'integer'
            return kind, converted
    return 'char', [None if _blank(value) else _as_text(value) for value in values]


def _safe_code(label, prefix):
    ascii_label = unicodedata.normalize('NFKD', label).encode('ascii', 'ignore').decode().lower()
    value = re.sub(r'[^a-z0-9]+', '_', ascii_label).strip('_')
    return value if value and value[0].isalpha() else f'{prefix}_{value}'.rstrip('_')


def _unique_name(text, used, maximum, separator):
    base = text[:maximum]
    candidate = base
    index = 2
    while candidate.casefold() in used:
        suffix = separator.format(index)
        candidate = base[:maximum - len(suffix)] + suffix
        index += 1
    used.add(candidate.casefold())
    return candidate


def _typed_data(raw_rows):
    rows = []
    for number, row in enumerate(raw_rows, start=1):
        if number > MAX_GRID_ROWS:
            raise ValidationError(_('Mantenga los datos dentro de las primeras 10.000 filas.'))
        row = list(row)
        while row and _blank(row[-1]):
            row.pop()
        if not row or all(_blank(value) for value in row):
            continue
        if len(row) > MAX_COLUMNS:
            raise ValidationError(_('La tabla manual admite hasta 20 columnas.'))
        if len(rows) > MAX_ROWS:
            raise ValidationError(_('La tabla manual admite hasta 2.000 filas de datos.'))
        rows.append(row)
    if len(rows) < 2:
        raise ValidationError(_('El archivo necesita una fila de encabezados y al menos una fila de datos.'))
    width = max(map(len, rows))
    header, *data = [row + [None] * (width - len(row)) for row in rows]
    columns, content = [], []
    labels, keys = set(), set()
    for index, values in enumerate(zip(*data)):
        title = _as_text(header[index]).strip() if not _blank(header[index]) else _('Columna %s', index + 1)
        label = _unique_name(title, labels, 100, ' ({})')
        key = _unique_name(_safe_code(label, 'c'), keys, 40, '_{}')
        kind, converted = _typed_column(values)
        if kind == 'char' and any(value is not None and len(value) > 2000 for value in converted):
            raise ValidationError(_('La columna «%s» contiene un valor de texto de más de 2.000 caracteres.', label))
        columns.append({'key': key, 'label': label, 'type': kind})
        content.append(converted)
    return {'columns': columns, 'rows': [dict(zip((column['key'] for column in columns), row)) for row in zip(*content)]}


class BiReferenceImport(models.Model):
    _inherit = 'bi.dashboard'

    def _load_reference_file(self, encoded_data, filename, sheet, inspect=False):
        if sheet is not False and (not isinstance(sheet, str) or len(sheet) > 255):
            raise ValidationError(_('Seleccione una hoja válida.'))
        contents, name, extension = _decode_upload(encoded_data, filename)
        if extension == '.xlsx':
            worksheets, selected, data = _xlsx_data(contents, sheet, inspect=inspect)
        else:
            if sheet:
                raise ValidationError(_('Los archivos CSV solo contienen una tabla.'))
            worksheets, selected, data = [], False, _typed_data(_csv_rows(contents))
        return {'sheets': worksheets, 'sheet': selected, 'name': name or _('Tabla importada'), **data}

    @api.model
    def inspect_reference_file(self, dashboard_id, encoded_data, filename, sheet=False):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        data = dashboard._load_reference_file(encoded_data, filename, sheet, inspect=True)
        rows = data.pop('rows')
        return {**data, 'row_count': len(rows), 'preview_rows': rows[:PREVIEW_ROWS]}

    @api.model
    def import_reference_file(self, dashboard_id, encoded_data, filename, sheet=False, name=False):
        dashboard = self.browse(int(dashboard_id)).exists()
        if not dashboard:
            raise ValidationError(_('El tablero solicitado no existe.'))
        dashboard._check_can_edit()
        data = dashboard._load_reference_file(encoded_data, filename, sheet)
        name = data['name'] if name is False else name
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise ValidationError(_('Escriba un nombre de tabla de hasta 100 caracteres.'))
        name = name.strip()
        base_code = _safe_code(name, 'tabla')
        if len(base_code) < 2:
            base_code = 'tabla_' + base_code
        # Serialize name allocation for concurrent imports on the same dashboard.
        self.env.cr.execute('SELECT id FROM bi_dashboard WHERE id = %s FOR UPDATE', [dashboard.id])
        existing = set(self.env['bi.reference.table'].search([('dashboard_id', '=', dashboard.id)]).mapped('code'))
        code = _unique_name(base_code, existing, 60, '_{}')
        dates = [column['key'] for column in data['columns'] if column['type'] == 'date']
        return self.save_reference_table(dashboard.id, {
            'name': name, 'code': code, 'date_key': dates[0] if len(dates) == 1 else '',
            'columns': data['columns'], 'rows': data['rows'],
        })
