"""Pure-Python BioWare NWN Campaign Database (.dbf / xBase DBF III) reader & writer."""

from dataclasses import dataclass
import struct
from typing import List, Tuple


@dataclass
class CampaignVariable:
    name: str
    var_type: str  # 'INT', 'FLT', 'STR', 'VEC', 'LOC'
    player_id: str
    value: str
    deleted: bool = False


class CampaignDatabase:
    """Minimal xBase DBF III reader/writer compatible with NWN Campaign DBs."""

    _FIELDS = (
        ('VARNAME', 'C', 32),
        ('VARTYPE', 'C', 4),
        ('PLAYERID', 'C', 32),
        ('VAL', 'C', 128),
    )

    def __init__(self, variables: List[CampaignVariable] = None):
        self.variables: List[CampaignVariable] = list(variables or ())

    @classmethod
    def from_bytes(cls, dbf_bytes: bytes) -> 'CampaignDatabase':
        if not dbf_bytes or len(dbf_bytes) < 32:
            return cls([])
        num_records, header_len, record_len = struct.unpack('<IHH', dbf_bytes[4:12])
        fields = []
        pos = 32
        while pos + 32 <= header_len and dbf_bytes[pos] != 0x0D:
            raw_name = dbf_bytes[pos:pos + 11].split(b'\x00', 1)[0].decode('latin1', errors='replace').strip()
            ftype = chr(dbf_bytes[pos + 11])
            flen = dbf_bytes[pos + 16]
            fields.append((raw_name.upper(), ftype, flen))
            pos += 32

        variables: List[CampaignVariable] = []
        rec_pos = header_len
        for _ in range(num_records):
            if rec_pos + record_len > len(dbf_bytes):
                break
            rec = dbf_bytes[rec_pos:rec_pos + record_len]
            rec_pos += record_len
            deleted = (rec[0] == 0x2A)
            offset = 1
            vals = {}
            for fname, _ft, flen in fields:
                vals[fname] = rec[offset:offset + flen].decode('latin1', errors='replace').strip('\x00 ')
                offset += flen
            variables.append(CampaignVariable(
                name=vals.get('VARNAME', ''),
                var_type=vals.get('VARTYPE', 'STR') or 'STR',
                player_id=vals.get('PLAYERID', ''),
                value=vals.get('VAL', ''),
                deleted=deleted,
            ))
        return cls(variables)

    def to_bytes(self) -> bytes:
        header_len = 32 + 32 * len(self._FIELDS) + 1
        record_len = 1 + sum(flen for _, _, flen in self._FIELDS)
        out = bytearray()
        # DBF III header (32 bytes)
        out.extend(struct.pack('<BBBB', 0x03, 26, 12, 20))
        out.extend(struct.pack('<IHH', len(self.variables), header_len, record_len))
        out.extend(b'\x00' * 20)
        # Field descriptors
        for fname, ftype, flen in self._FIELDS:
            nb = fname.encode('latin1')[:11].ljust(11, b'\x00')
            out.extend(nb)
            out.append(ord(ftype))
            out.extend(b'\x00' * 4)
            out.append(flen)
            out.extend(b'\x00' * 15)
        out.append(0x0D)
        # Records
        for var in self.variables:
            out.append(0x2A if var.deleted else 0x20)
            row_map = {
                'VARNAME': var.name,
                'VARTYPE': var.var_type,
                'PLAYERID': var.player_id,
                'VAL': var.value,
            }
            for fname, _ft, flen in self._FIELDS:
                raw = str(row_map[fname] or '').encode('latin1', errors='replace')[:flen]
                out.extend(raw.ljust(flen, b' '))
        out.append(0x1A)
        return bytes(out)
