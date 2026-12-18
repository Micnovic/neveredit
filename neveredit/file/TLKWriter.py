"""wx-free binary BioWare TLK V3.0 serializer."""

import struct


def write_tlk_bytes(entries, language_id=0):
    """Serialize ``[(strref_id, text), ...]`` or ``[text, ...]`` into ``TLK V3.0`` bytes."""
    if not entries:
        return b'TLK V3.0' + struct.pack('<III', int(language_id), 0, 20)

    if isinstance(entries[0], tuple):
        max_id = max(int(sid) for sid, _ in entries)
        by_id = {int(sid): str(txt or '') for sid, txt in entries}
        texts = [by_id.get(i, '') for i in range(max_id + 1)]
    else:
        texts = [str(txt or '') for txt in entries]

    count = len(texts)
    header_size = 20
    entry_size = 40
    string_entries_offset = header_size + count * entry_size

    encoded = [t.encode('latin1', errors='replace') for t in texts]
    header = b'TLK V3.0' + struct.pack('<III', int(language_id), count, string_entries_offset)

    table_chunks = []
    cur_offset = 0
    for raw in encoded:
        flags = 1 if raw else 0
        # Flags(4), SoundResRef(16), VolumeVar(4), PitchVar(4), OffsetToString(4), StringSize(4), SoundLength(4)
        table_chunks.append(struct.pack(
            '<I16sIIIIf',
            flags, b'\0' * 16, 0, 0, cur_offset, len(raw), 0.0,
        ))
        cur_offset += len(raw)

    return header + b''.join(table_chunks) + b''.join(encoded)
