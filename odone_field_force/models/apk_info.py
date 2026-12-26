# -*- coding: utf-8 -*-
"""Lee de un APK (Android) o de un IPA (iPhone) su identificador y su versión, sin
dependencias externas.

Un APK es un ZIP cuyo AndroidManifest.xml va en el formato binario de Android (AXML).
Aquí solo se lee lo necesario: los atributos `package`, `versionCode` y `versionName`
de la etiqueta <manifest>.
"""
import io
import plistlib
import re
import struct
import zipfile
from xml.parsers.expat import ExpatError

CHUNK_XML = 0x0003
CHUNK_STRING_POOL = 0x0001
CHUNK_RESOURCE_MAP = 0x0180
CHUNK_START_ELEMENT = 0x0102
UTF8_FLAG = 0x0100
TYPE_STRING = 0x03
NO_INDEX = 0xFFFFFFFF
# Identificadores de recurso de android:versionCode y android:versionName
RES_VERSION_CODE = 0x0101021B
RES_VERSION_NAME = 0x0101021C


def read_apk_info(content):
    """Devuelve {'package', 'version_name', 'version_code'} con lo que se pudo leer.

    Lanza ValueError si el archivo no es un APK (no es un ZIP con AndroidManifest.xml).
    Si el manifiesto no se entiende devuelve un diccionario vacío: el archivo se acepta
    y la versión se escribe a mano.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            manifest = archive.read('AndroidManifest.xml')
    except (zipfile.BadZipFile, KeyError, OSError):
        raise ValueError("not an apk")
    try:
        return _parse_manifest(manifest)
    except (struct.error, IndexError, ValueError):
        return {}


IPA_INFO_PLIST = re.compile(r'^Payload/[^/]+\.app/Info\.plist$')


def read_ipa_info(content):
    """Lo mismo que read_apk_info, para la app de iPhone.

    Un IPA es un ZIP con la app en Payload/<nombre>.app; la versión está en su Info.plist.
    Lanza ValueError si el archivo no es un IPA. Si el Info.plist no se entiende devuelve
    un diccionario vacío.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            name = next((item for item in archive.namelist() if IPA_INFO_PLIST.match(item)), None)
            if not name:
                raise ValueError("not an ipa")
            raw = archive.read(name)
    except (zipfile.BadZipFile, OSError):
        raise ValueError("not an ipa")
    try:
        plist = plistlib.loads(raw)
    except (plistlib.InvalidFileException, ExpatError, ValueError, TypeError, OverflowError):
        return {}
    if not isinstance(plist, dict):
        return {}
    build = str(plist.get('CFBundleVersion') or '')
    return {
        'package': plist.get('CFBundleIdentifier') or False,
        'version_name': plist.get('CFBundleShortVersionString') or False,
        # En iPhone el número de compilación puede no ser un entero (1.2.3): entonces queda en 0.
        'version_code': int(build) if build.isdigit() else 0,
    }


def _string_pool(data, pos):
    _type, header_size, _size, count, _styles, flags, strings_start, _styles_start = struct.unpack_from(
        '<HHIIIIII', data, pos)
    strings = []
    for index in range(count):
        offset = pos + strings_start + struct.unpack_from('<I', data, pos + header_size + 4 * index)[0]
        if flags & UTF8_FLAG:
            # longitud en UTF-16 (se ignora) y longitud en bytes, cada una de 1 o 2 bytes
            offset += 2 if data[offset] & 0x80 else 1
            length = data[offset]
            if length & 0x80:
                length = ((length & 0x7F) << 8) | data[offset + 1]
                offset += 2
            else:
                offset += 1
            strings.append(data[offset:offset + length].decode('utf-8', 'replace'))
        else:
            length = struct.unpack_from('<H', data, offset)[0]
            offset += 2
            if length & 0x8000:
                length = ((length & 0x7FFF) << 16) | struct.unpack_from('<H', data, offset)[0]
                offset += 2
            strings.append(data[offset:offset + 2 * length].decode('utf-16-le', 'replace'))
    return strings


def _parse_manifest(data):
    chunk_type, pos = struct.unpack_from('<HH', data, 0)
    if chunk_type != CHUNK_XML:
        raise ValueError("not binary xml")
    strings, resource_ids = [], []
    while pos + 8 <= len(data):
        chunk_type, header_size, size = struct.unpack_from('<HHI', data, pos)
        if size < 8:
            break
        if chunk_type == CHUNK_STRING_POOL:
            strings = _string_pool(data, pos)
        elif chunk_type == CHUNK_RESOURCE_MAP:
            resource_ids = struct.unpack_from('<%dI' % ((size - header_size) // 4), data, pos + header_size)
        elif chunk_type == CHUNK_START_ELEMENT:
            _ns, name, attr_start, attr_size, attr_count = struct.unpack_from('<IIHHH', data, pos + header_size)
            if strings[name] == 'manifest':
                return _manifest_attributes(
                    data, pos + header_size + attr_start, attr_size, attr_count, strings, resource_ids)
        pos += size
    raise ValueError("manifest tag not found")


def _manifest_attributes(data, base, attr_size, attr_count, strings, resource_ids):
    info = {}
    for index in range(attr_count):
        _ns, name, raw, _size, _res0, value_type, value = struct.unpack_from(
            '<IIIHBBI', data, base + index * attr_size)
        resource_id = resource_ids[name] if name < len(resource_ids) else 0
        attribute = strings[name] if name < len(strings) else ''
        text = strings[value] if value_type == TYPE_STRING else (strings[raw] if raw != NO_INDEX else str(value))
        if resource_id == RES_VERSION_CODE or attribute == 'versionCode':
            info['version_code'] = value
        elif resource_id == RES_VERSION_NAME or attribute == 'versionName':
            info['version_name'] = text
        elif attribute == 'package':
            info['package'] = text
    return info
