"""Format-independent codec interface for editable resources."""

import io
from abc import ABC, abstractmethod

from neveredit.file.GFFFile import GFFFile
from neveredit.file.TwoDAFile import TwoDAFile
from neveredit.game.ResourceManager import ResourceManager


class ResourceCodec(ABC):
    """Encode/decode contract between raw archive bytes and an editable model."""

    name = 'generic'

    @abstractmethod
    def decode(self, raw_bytes):
        """Parse *raw_bytes* into a mutable model object."""

    @abstractmethod
    def encode(self, model):
        """Serialize *model* back into ``bytes``."""

    @abstractmethod
    def clone(self, model):
        """Return an independent deep copy of *model*."""


class GFFCodec(ResourceCodec):
    """Codec for all BioWare GFF-family resources."""

    name = 'gff'

    def decode(self, raw_bytes):
        gff = GFFFile()
        gff.fromFile(io.BytesIO(bytes(raw_bytes)), 0)
        return gff

    def encode(self, model):
        buf = io.BytesIO()
        model.toFile(buf, 0)
        return buf.getvalue()

    def clone(self, model):
        return model.clone()


class TextDocument:
    """Mutable wrapper for plain-text and script resources."""

    def __init__(self, text=''):
        self.text = str(text)

    def __str__(self):
        return self.text


class TextCodec(ResourceCodec):
    """Codec for plain-text and NWScript resources."""

    name = 'text'

    def decode(self, raw_bytes):
        return TextDocument(bytes(raw_bytes).decode('latin1', errors='replace'))

    def encode(self, model):
        text = model.text if isinstance(model, TextDocument) else str(model)
        return text.encode('latin1', errors='replace')

    def clone(self, model):
        text = model.text if isinstance(model, TextDocument) else str(model)
        return TextDocument(text)


def _format_twoda_cell(value):
    text = str(value).strip()
    if not text:
        return '****'
    if any(ch.isspace() for ch in text) and not (text.startswith('"') and text.endswith('"')):
        return '"{}"'.format(text.replace('"', ''))
    return text


class TwoDACodec(ResourceCodec):
    """Codec for BioWare 2DA table resources."""

    name = '2da'

    def decode(self, raw_bytes):
        twoda = TwoDAFile()
        twoda.fromFile(io.StringIO(bytes(raw_bytes).decode('latin1', errors='replace')))
        return twoda

    def encode(self, model):
        header_type = getattr(model, 'type', '2DA') or '2DA'
        header_ver = getattr(model, 'version', 'V2.0') or 'V2.0'
        labels = list(getattr(model, 'columnLabels', []))
        rows = list(getattr(model, 'rows', []))

        col_count = len(labels)
        data_cols = labels[1:] if labels and labels[0] == 'RowNumber' else labels

        formatted_rows = []
        for idx, row in enumerate(rows):
            cells = list(row)
            if len(cells) < col_count:
                cells.extend(['****'] * (col_count - len(cells)))
            formatted = [str(cells[0] if cells else idx)]
            formatted.extend(_format_twoda_cell(c) for c in cells[1:col_count])
            formatted_rows.append(formatted)

        widths = [max(4, len(str(len(formatted_rows))))]
        for col_i, col_name in enumerate(data_cols):
            w = len(str(col_name))
            for r in formatted_rows:
                if col_i + 1 < len(r):
                    w = max(w, len(r[col_i + 1]))
            widths.append(w)

        lines = ['{} {}'.format(header_type, header_ver), '']
        header_line = ' ' * (widths[0] + 2) + '  '.join(
            str(name).ljust(widths[i + 1]) for i, name in enumerate(data_cols)
        ).rstrip()
        lines.append(header_line)

        for r in formatted_rows:
            row_line = '  '.join(
                r[i].ljust(widths[i]) if i < len(widths) else r[i]
                for i in range(len(r))
            ).rstrip()
            lines.append(row_line)

        return ('\r\n'.join(lines) + '\r\n').encode('latin1', errors='replace')

    def clone(self, model):
        return self.decode(self.encode(model))


class BinaryDocument:
    """Mutable wrapper for binary/media resources (images, audio)."""

    def __init__(self, data=b''):
        self.data = bytes(data)


class BinaryCodec(ResourceCodec):
    """Pass-through codec for replaceable binary/media resources."""

    name = 'binary'

    def decode(self, raw_bytes):
        return BinaryDocument(raw_bytes)

    def encode(self, model):
        return bytes(model.data if isinstance(model, BinaryDocument) else model)

    def clone(self, model):
        return BinaryDocument(self.encode(model))


_GFF_CODEC = GFFCodec()
_TEXT_CODEC = TextCodec()
_TWODA_CODEC = TwoDACodec()
_BINARY_CODEC = BinaryCodec()

TEXT_EDITABLE_EXTENSIONS = frozenset({'NSS', 'TXT', 'INI', 'TXI', 'SET', 'DFT', 'NDB'})
BINARY_EDITABLE_EXTENSIONS = frozenset({
    'TGA', 'BMP', 'DDS', 'PNG', 'JPG', 'JPEG', 'WAV', 'BMU', 'MP3', 'SSF',
})


def codec_for_extension(ext):
    """Return a :class:`ResourceCodec` for *ext*, or ``None`` if not editable yet."""
    if not ext:
        return None
    upper = str(ext).upper()
    if upper in ResourceManager.GFFFILETYPES:
        return _GFF_CODEC
    if upper in TEXT_EDITABLE_EXTENSIONS:
        return _TEXT_CODEC
    if upper == '2DA':
        return _TWODA_CODEC
    if upper in BINARY_EDITABLE_EXTENSIONS:
        return _BINARY_CODEC
    return None
