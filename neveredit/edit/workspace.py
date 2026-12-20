"""Workspace managing open editable documents, dirty state, and change events."""

from dataclasses import dataclass
from typing import Any, Optional

from .codecs import codec_for_extension
from .document import ResourceDocument


@dataclass(frozen=True)
class WorkspaceEvent:
    """Notification emitted when a document or archive state changes."""

    kind: str  # 'document_changed', 'dirty_changed', 'reverted', 'saved', 'cleared', 'resource_added', 'resource_deleted'
    key: Optional[tuple] = None
    path: Any = None
    source: Any = None
    structural: bool = False


class EditWorkspace:
    """Format-independent overlay of editable documents over an open archive."""

    def __init__(self):
        self._documents = {}
        self._added = {}
        self._deleted = set()
        self._listeners = []
        self._seq = 0

    def subscribe(self, callback):
        if callback not in self._listeners:
            self._listeners.append(callback)

    def unsubscribe(self, callback):
        if callback in self._listeners:
            self._listeners.remove(callback)

    def _emit(self, event):
        for listener in list(self._listeners):
            listener(event)

    @staticmethod
    def is_editable(entry):
        """Only resources belonging to the open archive with a codec are editable."""
        if entry is None:
            return False
        if str(getattr(entry, 'source', '')).casefold() != 'module':
            return False
        return codec_for_extension(getattr(entry, 'ext', '')) is not None

    def get_document(self, key):
        return self._documents.get(key)

    def open_document(self, entry, raw_bytes):
        """Return the cached :class:`ResourceDocument` for *entry*, creating it if needed."""
        doc = self._documents.get(entry.key)
        if doc is not None:
            return doc
        codec = codec_for_extension(entry.ext)
        if codec is None:
            return None
        doc = ResourceDocument(entry.key, entry.name, entry.ext, codec, raw_bytes)
        self._documents[entry.key] = doc
        return doc

    def transaction(self, label=''):
        """Context manager grouping commands across multiple documents for atomic Undo/Redo."""
        workspace = self
        if not hasattr(self, '_tx_seq'):
            self._tx_seq = 0
            self._active_tx_id = None

        class _TxCtx:
            def __enter__(self_ctx):
                workspace._tx_seq += 1
                self_ctx.tx_id = workspace._tx_seq
                self_ctx._prev = getattr(workspace, '_active_tx_id', None)
                workspace._active_tx_id = self_ctx.tx_id
                return self_ctx.tx_id

            def __exit__(self_ctx, exc_type, exc_val, exc_tb):
                workspace._active_tx_id = self_ctx._prev
                return False

        return _TxCtx()

    def execute_command(self, key, command, source=None):
        """Execute *command* on the document for *key* and emit notifications."""
        doc = self._documents[key]
        was_dirty = doc.is_dirty
        self._seq += 1
        command._workspace_seq = self._seq
        active_tx = getattr(self, '_active_tx_id', None)
        if active_tx is not None:
            command._transaction_id = active_tx
        doc.execute(command)
        self._emit(WorkspaceEvent(
            kind='document_changed',
            key=key,
            path=getattr(command, 'affected_path', None),
            source=source,
            structural=bool(getattr(command, 'structural', False)),
        ))
        if doc.is_dirty != was_dirty:
            self._emit(WorkspaceEvent(kind='dirty_changed', key=key, source=source))
        return command

    def _undo_single(self, key, source=None):
        doc = self._documents.get(key)
        was_dirty = doc.is_dirty
        cmd = doc.undo()
        self._emit(WorkspaceEvent(
            kind='document_changed',
            key=key,
            path=getattr(cmd, 'affected_path', None),
            source=source,
            structural=bool(getattr(cmd, 'structural', False)),
        ))
        if doc.is_dirty != was_dirty:
            self._emit(WorkspaceEvent(kind='dirty_changed', key=key, source=source))
        return cmd

    def undo(self, key, source=None):
        doc = self._documents.get(key)
        if doc is None or not doc.can_undo:
            return None
        cmd = self._undo_single(key, source=source)
        tx_id = getattr(cmd, '_transaction_id', None)
        if tx_id is not None:
            for other_key, other_doc in list(self._documents.items()):
                if other_key == key or not other_doc.can_undo:
                    continue
                top = other_doc.stack.peek_undo() if hasattr(other_doc, 'stack') else (
                    other_doc.command_stack.peek_undo() if hasattr(other_doc, 'command_stack') else None
                )
                if top is not None and getattr(top, '_transaction_id', None) == tx_id:
                    self._undo_single(other_key, source=source)
        return cmd

    def _redo_single(self, key, source=None):
        doc = self._documents.get(key)
        was_dirty = doc.is_dirty
        cmd = doc.redo()
        self._emit(WorkspaceEvent(
            kind='document_changed',
            key=key,
            path=getattr(cmd, 'affected_path', None),
            source=source,
            structural=bool(getattr(cmd, 'structural', False)),
        ))
        if doc.is_dirty != was_dirty:
            self._emit(WorkspaceEvent(kind='dirty_changed', key=key, source=source))
        return cmd

    def redo(self, key, source=None):
        doc = self._documents.get(key)
        if doc is None or not doc.can_redo:
            return None
        cmd = self._redo_single(key, source=source)
        tx_id = getattr(cmd, '_transaction_id', None)
        if tx_id is not None:
            for other_key, other_doc in list(self._documents.items()):
                if other_key == key or not other_doc.can_redo:
                    continue
                top = other_doc.stack.peek_redo() if hasattr(other_doc, 'stack') else (
                    other_doc.command_stack.peek_redo() if hasattr(other_doc, 'command_stack') else None
                )
                if top is not None and getattr(top, '_transaction_id', None) == tx_id:
                    self._redo_single(other_key, source=source)
        return cmd

    def peek_undo(self, keys):
        """Return ``(key, command)`` for the most recent undoable command in *keys*."""
        best_key = None
        best_cmd = None
        best_seq = -1
        for key in keys or ():
            doc = self._documents.get(key)
            if doc is None or not doc.can_undo:
                continue
            cmd = doc.command_stack.peek_undo()
            seq = getattr(cmd, '_workspace_seq', 0)
            if seq > best_seq:
                best_seq = seq
                best_key = key
                best_cmd = cmd
        return best_key, best_cmd

    def peek_redo(self, keys):
        """Return ``(key, command)`` for the next chronological redoable command in *keys*."""
        best_key = None
        best_cmd = None
        best_seq = None
        for key in keys or ():
            doc = self._documents.get(key)
            if doc is None or not doc.can_redo:
                continue
            cmd = doc.command_stack.peek_redo()
            seq = getattr(cmd, '_workspace_seq', 0)
            if best_seq is None or seq < best_seq:
                best_seq = seq
                best_key = key
                best_cmd = cmd
        return best_key, best_cmd

    def undo_any(self, keys, source=None):
        """Undo the most recent command across *keys*."""
        key, _cmd = self.peek_undo(keys)
        if key is None:
            return None
        return self.undo(key, source=source)

    def redo_any(self, keys, source=None):
        """Redo the next chronological command across *keys*."""
        key, _cmd = self.peek_redo(keys)
        if key is None:
            return None
        return self.redo(key, source=source)

    def revert_document(self, key, source=None):
        doc = self._documents.get(key)
        if doc is None:
            return False
        was_dirty = doc.is_dirty
        doc.revert()
        self._emit(WorkspaceEvent(kind='reverted', key=key, source=source))
        self._emit(WorkspaceEvent(kind='document_changed', key=key, source=source))
        if was_dirty:
            self._emit(WorkspaceEvent(kind='dirty_changed', key=key, source=source))
        return True

    def is_dirty(self, key):
        if key in self._added or key in self._deleted:
            return True
        doc = self._documents.get(key)
        return doc.is_dirty if doc is not None else False

    def dirty_keys(self):
        keys = {key for key, doc in self._documents.items() if doc.is_dirty}
        keys.update(self._added.keys())
        keys.update(self._deleted)
        return list(keys)

    def has_dirty(self):
        return (
            bool(self._added)
            or bool(self._deleted)
            or any(doc.is_dirty for doc in self._documents.values())
        )

    def add_resource(self, key, raw_bytes, source=None):
        """Stage a new or replaced raw resource in the workspace."""
        was_dirty = self.is_dirty(key)
        self._deleted.discard(key)
        self._documents.pop(key, None)
        self._added[key] = bytes(raw_bytes)
        self._emit(WorkspaceEvent(kind='resource_added', key=key, source=source, structural=True))
        if not was_dirty:
            self._emit(WorkspaceEvent(kind='dirty_changed', key=key, source=source))

    def delete_resource(self, key, source=None, existed_in_archive=True):
        """Stage deletion of *key* from the open archive."""
        was_dirty = self.is_dirty(key)
        self._added.pop(key, None)
        self._documents.pop(key, None)
        if existed_in_archive:
            self._deleted.add(key)
        else:
            self._deleted.discard(key)
        self._emit(WorkspaceEvent(kind='resource_deleted', key=key, source=source, structural=True))
        if self.is_dirty(key) != was_dirty:
            self._emit(WorkspaceEvent(kind='dirty_changed', key=key, source=source))

    def rename_resource(self, old_key, new_key, raw_bytes, source=None, existed_in_archive=True):
        """Stage a rename from *old_key* to *new_key*."""
        if old_key == new_key:
            return
        self.add_resource(new_key, raw_bytes, source=source)
        self.delete_resource(old_key, source=source, existed_in_archive=existed_in_archive)

    def added_keys(self):
        return dict(self._added)

    def deleted_keys(self):
        return set(self._deleted)

    def collect_removals(self):
        """Return the set of archive keys staged for deletion."""
        return set(self._deleted)

    def get_override_model(self, key):
        doc = self._documents.get(key)
        if doc is not None and doc.is_dirty:
            return doc.model
        return None

    def get_override_bytes(self, key):
        if key in self._deleted:
            return None
        doc = self._documents.get(key)
        if doc is not None and doc.is_dirty:
            return doc.serialize()
        if key in self._added:
            return self._added[key]
        return None

    def collect_save_payload(self):
        """Serialize all dirty and added resources to ``{key: bytes}`` (call on UI thread)."""
        payload = {}
        for key, raw in self._added.items():
            if key not in self._deleted:
                payload[key] = bytes(raw)
        for key, doc in self._documents.items():
            if key in self._deleted:
                continue
            if doc.is_dirty:
                payload[key] = doc.serialize()
        return payload

    def mark_saved(self, saved_payload=None, removed_keys=None):
        """Mark all (or specified) dirty/added/deleted resources as saved after disk write."""
        saved_payload = saved_payload or {}
        removed_keys = set(removed_keys) if removed_keys is not None else set(self._deleted)
        changed_keys = set()
        for key in list(self._added.keys()):
            if not saved_payload or key in saved_payload:
                self._added.pop(key, None)
                changed_keys.add(key)
        for key in list(self._deleted):
            if key in removed_keys:
                self._deleted.discard(key)
                changed_keys.add(key)
        for key, doc in self._documents.items():
            if key in saved_payload or doc.is_dirty:
                was_dirty = doc.is_dirty
                doc.mark_saved(saved_payload.get(key))
                if was_dirty:
                    changed_keys.add(key)
        for key in changed_keys:
            self._emit(WorkspaceEvent(kind='dirty_changed', key=key))
        self._emit(WorkspaceEvent(kind='saved'))

    def clear(self):
        self._documents.clear()
        self._added.clear()
        self._deleted.clear()
        self._emit(WorkspaceEvent(kind='cleared'))
