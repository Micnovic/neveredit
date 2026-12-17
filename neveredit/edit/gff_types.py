"""GFF field type specifications, validation, and text conversion.

String encoding is isolated here via :data:`DEFAULT_ENCODING` so future
support for additional encodings (e.g. ``cp1251`` or ``utf-8`` for NWN:EE)
can be added in one place.
"""

import math

from neveredit.file.CExoLocString import CExoLocString
from neveredit.file.GFFFile import FIELDTYPENAMES, FIELDTYPES, GFFStruct


DEFAULT_ENCODING = 'latin1'
LABEL_MAX_LEN = 16

GFF_TYPE_NAMES = [FIELDTYPES[i] for i in sorted(FIELDTYPES)]

INT_RANGES = {
    'BYTE': (0, 255),
    'WORD': (0, 65535),
    'SHORT': (-32768, 32767),
    'DWORD': (0, 0xFFFFFFFF),
    'INT': (-0x80000000, 0x7FFFFFFF),
    'DWORD64': (0, 0xFFFFFFFFFFFFFFFF),
    'INT64': (-0x8000000000000000, 0x7FFFFFFFFFFFFFFF),
}

FLOAT_TYPES = {'FLOAT', 'DOUBLE'}
RESREF_MAX_LEN = 16


def type_name_for_id(type_id):
    return FIELDTYPES.get(type_id, str(type_id))


def type_id_for_name(type_name):
    if type_name not in FIELDTYPENAMES:
        raise ValueError('Unknown GFF field type: {!r}'.format(type_name))
    return FIELDTYPENAMES[type_name]


def validate_field_label(label):
    """Validate a GFF field label (1..16 printable ASCII characters, no NUL)."""
    if not isinstance(label, str):
        raise ValueError('Field label must be a string')
    if not label:
        raise ValueError('Field label cannot be empty')
    if len(label) > LABEL_MAX_LEN:
        raise ValueError('Field label must be at most {} characters'.format(LABEL_MAX_LEN))
    if '\x00' in label:
        raise ValueError('Field label cannot contain NUL characters')
    try:
        label.encode('ascii')
    except UnicodeEncodeError as exc:
        raise ValueError('Field label must contain only ASCII characters') from exc
    return label


def default_gff_value(type_name):
    """Return a valid default value for a newly created GFF field of *type_name*."""
    if type_name in INT_RANGES:
        return 0
    if type_name == 'CHAR':
        return ' '
    if type_name in FLOAT_TYPES:
        return 0.0
    if type_name == 'CExoString':
        return ''
    if type_name == 'ResRef':
        return ''
    if type_name == 'CExoLocString':
        return (-1, [])
    if type_name == 'VOID':
        return b''
    if type_name == 'Struct':
        return GFFStruct(0)
    if type_name == 'List':
        return []
    raise ValueError('Unknown GFF field type: {!r}'.format(type_name))


def validate_struct_id(value):
    """Validate a GFFStruct type ID (unsigned 32-bit integer)."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError('Struct ID must be an integer')
    if not (0 <= value <= 0xFFFFFFFF):
        raise ValueError('Struct ID must be between 0 and {}'.format(0xFFFFFFFF))
    return value


def normalize_loc_string(value, encoding=DEFAULT_ENCODING):
    """Normalize a CExoLocString value into ``(strref, [(lang_index, text), ...])``."""
    if isinstance(value, CExoLocString):
        value = value.toGFFEntry()
    if not (isinstance(value, (tuple, list)) and len(value) == 2):
        raise ValueError('CExoLocString must be a (strref, strings) pair')

    strref, entries = value
    if isinstance(strref, bool) or not isinstance(strref, int):
        raise ValueError('StrRef must be an integer')
    if not (-1 <= strref <= 0xFFFFFFFF):
        raise ValueError('StrRef must be -1 or between 0 and {}'.format(0xFFFFFFFF))
    if strref == 0xFFFFFFFF:
        strref = -1

    if isinstance(entries, dict):
        items = list(entries.items())
    else:
        items = list(entries)

    normalized = []
    seen = set()
    for pair in items:
        if not (isinstance(pair, (tuple, list)) and len(pair) == 2):
            raise ValueError('Localized string entry must be (lang_index, text)')
        lang_idx, text = pair
        if isinstance(lang_idx, bool) or not isinstance(lang_idx, int) or lang_idx < 0:
            raise ValueError('Language index must be a non-negative integer')
        if lang_idx in seen:
            raise ValueError('Duplicate language index: {}'.format(lang_idx))
        seen.add(lang_idx)
        if not isinstance(text, str):
            raise ValueError('Localized string text must be a string')
        _check_encoding(text, encoding, 'Localized string')
        normalized.append((lang_idx, text))

    normalized.sort(key=lambda item: item[0])
    return (strref, normalized)


def _check_encoding(text, encoding, label):
    try:
        text.encode(encoding)
    except UnicodeEncodeError as exc:
        raise ValueError(
            '{} contains characters not representable in {}: {}'.format(label, encoding, exc)
        ) from exc


def validate_gff_value(type_name, value, encoding=DEFAULT_ENCODING):
    """Validate and normalize *value* for a GFF field of *type_name*."""
    if type_name in INT_RANGES:
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError('{} value must be an integer'.format(type_name))
        low, high = INT_RANGES[type_name]
        if not (low <= value <= high):
            raise ValueError('{} must be between {} and {}'.format(type_name, low, high))
        return value

    if type_name == 'CHAR':
        if isinstance(value, str):
            encoded = value.encode(encoding)
            if len(encoded) != 1:
                raise ValueError('CHAR must be a single {} character'.format(encoding))
            return value
        raise ValueError('CHAR value must be a single character string')

    if type_name in FLOAT_TYPES:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError('{} value must be a number'.format(type_name))
        fval = float(value)
        if not math.isfinite(fval):
            raise ValueError('{} value must be finite'.format(type_name))
        return fval

    if type_name == 'CExoString':
        if not isinstance(value, str):
            raise ValueError('CExoString value must be a string')
        _check_encoding(value, encoding, 'CExoString')
        return value

    if type_name == 'ResRef':
        if not isinstance(value, str):
            raise ValueError('ResRef value must be a string')
        if len(value) > RESREF_MAX_LEN:
            raise ValueError('ResRef must be at most {} characters'.format(RESREF_MAX_LEN))
        try:
            value.encode('ascii')
        except UnicodeEncodeError as exc:
            raise ValueError('ResRef must contain only ASCII characters') from exc
        return value.lower()

    if type_name == 'CExoLocString':
        return normalize_loc_string(value, encoding=encoding)

    if type_name == 'VOID':
        if isinstance(value, (bytes, bytearray)):
            return bytes(value)
        raise ValueError('VOID value must be bytes')

    raise ValueError('Unsupported editable GFF type: {}'.format(type_name))


def parse_scalar_text(type_name, text, encoding=DEFAULT_ENCODING):
    """Parse user-entered *text* into a validated Python value for *type_name*."""
    if type_name in INT_RANGES:
        stripped = text.strip()
        if not stripped:
            raise ValueError('{} value cannot be empty'.format(type_name))
        try:
            parsed = int(stripped, 0)
        except ValueError as exc:
            raise ValueError('Invalid integer for {}: {!r}'.format(type_name, stripped)) from exc
        return validate_gff_value(type_name, parsed, encoding=encoding)

    if type_name in FLOAT_TYPES:
        stripped = text.strip()
        if not stripped:
            raise ValueError('{} value cannot be empty'.format(type_name))
        try:
            parsed = float(stripped)
        except ValueError as exc:
            raise ValueError('Invalid number for {}: {!r}'.format(type_name, stripped)) from exc
        return validate_gff_value(type_name, parsed, encoding=encoding)

    if type_name == 'VOID':
        return parse_void_hex(text)

    return validate_gff_value(type_name, text, encoding=encoding)


def format_scalar_text(type_name, value):
    """Format a GFF scalar value for editing in a text control."""
    if type_name == 'VOID':
        return format_void_hex(value)
    if type_name in INT_RANGES or type_name in FLOAT_TYPES:
        return str(value)
    if value is None:
        return ''
    return str(value)


def parse_void_hex(text):
    """Parse whitespace-separated hex bytes into ``bytes``."""
    cleaned = ''.join(text.split())
    if not cleaned:
        return b''
    if len(cleaned) % 2 != 0:
        raise ValueError('Hex data must have an even number of hex digits')
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise ValueError('Invalid hex data: {}'.format(exc)) from exc


def format_void_hex(data):
    """Format raw ``bytes`` as space-separated uppercase hex bytes."""
    raw = bytes(data or b'')
    return ' '.join('{:02X}'.format(b) for b in raw)
