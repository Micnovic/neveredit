"""Format-independent codec interface for editable resources."""

import io
from abc import ABC, abstractmethod

from neveredit.file.GFFFile import GFFFile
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


_GFF_CODEC = GFFCodec()
_TEXT_CODEC = TextCodec()

TEXT_EDITABLE_EXTENSIONS = frozenset({'NSS', 'TXT', 'INI', 'TXI', 'SET', 'DFT', 'NDB'})


def codec_for_extension(ext):
    """Return a :class:`ResourceCodec` for *ext*, or ``None`` if not editable yet."""
    if not ext:
        return None
    upper = str(ext).upper()
    if upper in ResourceManager.GFFFILETYPES:
        return _GFF_CODEC
    if upper in TEXT_EDITABLE_EXTENSIONS:
        return _TEXT_CODEC
    return None
