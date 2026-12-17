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


_GFF_CODEC = GFFCodec()


def codec_for_extension(ext):
    """Return a :class:`ResourceCodec` for *ext*, or ``None`` if not editable yet."""
    if not ext:
        return None
    if str(ext).upper() in ResourceManager.GFFFILETYPES:
        return _GFF_CODEC
    return None
