"""wx-free BioWare NWScript bytecode (NCS V1.0) disassembler."""

import struct


_OPCODES = {
    0x01: 'CPDOWNSP',
    0x02: 'RSADD',
    0x03: 'CPTOPSP',
    0x04: 'CONST',
    0x05: 'ACTION',
    0x06: 'LOGANDII',
    0x07: 'LOGORII',
    0x08: 'INCORII',
    0x09: 'EXCORII',
    0x0A: 'BOOLANDII',
    0x0B: 'EQUAL',
    0x0C: 'NEQUAL',
    0x0D: 'GEQ',
    0x0E: 'GT',
    0x0F: 'LT',
    0x10: 'LEQ',
    0x11: 'SHLEFTII',
    0x12: 'SHRIGHTII',
    0x13: 'USHRIGHTII',
    0x14: 'ADD',
    0x15: 'SUB',
    0x16: 'MUL',
    0x17: 'DIV',
    0x18: 'MOD',
    0x19: 'NEG',
    0x1A: 'COMP',
    0x1B: 'MOVSP',
    0x1C: 'STORE_STATEALL',
    0x1D: 'JMP',
    0x1E: 'JSR',
    0x1F: 'JZ',
    0x20: 'RETN',
    0x21: 'DESTRUCT',
    0x22: 'NOTI',
    0x23: 'DECISP',
    0x24: 'INCISP',
    0x25: 'JNZ',
    0x26: 'CPDOWNBP',
    0x27: 'CPTOPBP',
    0x28: 'DECIBP',
    0x29: 'INCIBP',
    0x2A: 'SAVEBP',
    0x2B: 'RESTOREBP',
    0x2C: 'STORE_STATE',
    0x2D: 'NOP',
}

_TYPE_NAMES = {
    0x03: 'I',
    0x04: 'F',
    0x05: 'S',
    0x06: 'O',
    0x10: 'EFF',
    0x11: 'EVT',
    0x12: 'LOC',
    0x13: 'TAL',
    0x14: 'IP',
}


def disassemble_ncs(data):
    """Disassemble BioWare ``NCS V1.0`` bytecode into readable text."""
    raw = bytes(data or b'')
    if len(raw) < 13 or raw[:8] != b'NCS V1.0' or raw[8] != 0x42:
        return '; Invalid or non-NCS V1.0 data ({} bytes)\n'.format(len(raw))

    total_size = struct.unpack('>I', raw[9:13])[0]
    end = min(len(raw), total_size)
    lines = ['; NCS V1.0 ({} bytes)'.format(total_size)]
    pc = 13

    while pc + 2 <= end:
        op_addr = pc
        op = raw[pc]
        aux = raw[pc + 1]
        pc += 2
        mnemonic = _OPCODES.get(op, 'OP_{:02X}'.format(op))
        operand = ''

        if op in (0x01, 0x03, 0x26, 0x27) and pc + 6 <= end:
            off, sz = struct.unpack('>iH', raw[pc:pc + 6])
            pc += 6
            operand = '{}, {}'.format(off, sz)
        elif op == 0x04:  # CONST
            tname = _TYPE_NAMES.get(aux, '{:02X}'.format(aux))
            mnemonic = 'CONST' + tname
            if aux == 0x03 and pc + 4 <= end:
                val = struct.unpack('>i', raw[pc:pc + 4])[0]
                pc += 4
                operand = str(val)
            elif aux == 0x04 and pc + 4 <= end:
                val = struct.unpack('>f', raw[pc:pc + 4])[0]
                pc += 4
                operand = '{:.6g}'.format(val)
            elif aux == 0x05 and pc + 2 <= end:
                slen = struct.unpack('>H', raw[pc:pc + 2])[0]
                pc += 2
                sval = raw[pc:pc + slen].decode('latin1', errors='replace')
                pc += slen
                operand = repr(sval)
            elif aux == 0x06 and pc + 4 <= end:
                val = struct.unpack('>I', raw[pc:pc + 4])[0]
                pc += 4
                operand = '0x{:08X}'.format(val)
        elif op == 0x05 and pc + 3 <= end:  # ACTION
            routine, argc = struct.unpack('>HB', raw[pc:pc + 3])
            pc += 3
            operand = 'routine={}, args={}'.format(routine, argc)
        elif op in (0x1B, 0x23, 0x24, 0x28, 0x29) and pc + 4 <= end:
            val = struct.unpack('>i', raw[pc:pc + 4])[0]
            pc += 4
            operand = str(val)
        elif op in (0x1D, 0x1E, 0x1F, 0x25) and pc + 4 <= end:
            rel = struct.unpack('>i', raw[pc:pc + 4])[0]
            pc += 4
            operand = '0x{:08X} ({:+d})'.format(op_addr + rel, rel)
        elif op == 0x21 and pc + 6 <= end:  # DESTRUCT
            sz, off, keep = struct.unpack('>HHH', raw[pc:pc + 6])
            pc += 6
            operand = 'size={}, offset={}, keep={}'.format(sz, off, keep)
        elif op == 0x2C and pc + 8 <= end:  # STORE_STATE
            sz_bp, sz_sp = struct.unpack('>II', raw[pc:pc + 8])
            pc += 8
            operand = 'bp={}, sp={}'.format(sz_bp, sz_sp)
        elif op in (0x0B, 0x0C) and aux == 0x24 and pc + 2 <= end:
            sz = struct.unpack('>H', raw[pc:pc + 2])[0]
            pc += 2
            operand = 'struct_size={}'.format(sz)

        lines.append('{:08X}  {:12s} {}'.format(op_addr, mnemonic, operand).rstrip())

    return '\n'.join(lines) + '\n'
