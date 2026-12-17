"""Editable resource document wrapping a model, codec, and CommandStack."""

from .commands import CommandStack


class ResourceDocument:
    """In-memory editable representation of one archive resource."""

    def __init__(self, key, name, ext, codec, raw_bytes):
        self.key = key
        self.name = name
        self.ext = ext
        self.codec = codec
        self._base_bytes = bytes(raw_bytes)
        self.model = codec.decode(self._base_bytes)
        self.command_stack = CommandStack()

    @property
    def is_dirty(self):
        return self.command_stack.is_dirty

    @property
    def can_undo(self):
        return self.command_stack.can_undo

    @property
    def can_redo(self):
        return self.command_stack.can_redo

    def execute(self, command):
        return self.command_stack.execute(command)

    def undo(self):
        return self.command_stack.undo()

    def redo(self):
        return self.command_stack.redo()

    def serialize(self):
        """Serialize the current model state to raw bytes."""
        return self.codec.encode(self.model)

    def mark_saved(self, saved_bytes=None):
        """Record that the current state matches what is stored on disk."""
        self._base_bytes = bytes(saved_bytes) if saved_bytes is not None else self.serialize()
        self.command_stack.mark_saved()

    def revert(self):
        """Discard all unsaved edits and restore the last saved bytes."""
        self.model = self.codec.decode(self._base_bytes)
        self.command_stack.clear()
