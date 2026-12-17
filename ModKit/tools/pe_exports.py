#!/usr/bin/env python3
"""List the exported function names of a Windows DLL, so the native crypto
helpers the game uses can be called from the mod or from Python."""
import struct
import sys


def exports(path):
    data = open(path, 'rb').read()
    pe = struct.unpack_from('<I', data, 0x3C)[0]
    if data[pe:pe + 4] != b'PE\0\0':
        raise SystemExit('not a PE file')
    count = struct.unpack_from('<H', data, pe + 6)[0]
    opt_size = struct.unpack_from('<H', data, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from('<H', data, opt)[0]
    dirs = opt + (112 if magic == 0x20b else 96)
    export_rva, export_size = struct.unpack_from('<II', data, dirs)
    if export_rva == 0:
        return []

    sections = []
    table = opt + opt_size
    for i in range(count):
        at = table + i * 40
        name = data[at:at + 8].rstrip(b'\0').decode('ascii', 'replace')
        vsize, va, raw_size, raw = struct.unpack_from('<IIII', data, at + 8)
        sections.append((va, max(vsize, raw_size), raw, name))

    def offset(rva):
        for va, size, raw, name in sections:
            if va <= rva < va + size:
                return raw + (rva - va)
        raise SystemExit('bad rva %#x' % rva)

    at = offset(export_rva)
    names_rva, name_count = struct.unpack_from('<II', data, at + 32)
    names = offset(names_rva)
    result = []
    for i in range(name_count):
        rva = struct.unpack_from('<I', data, names + i * 4)[0]
        at = offset(rva)
        end = data.index(b'\0', at)
        result.append(data[at:end].decode('ascii', 'replace'))
    return result


if __name__ == '__main__':
    for path in sys.argv[1:]:
        print('==', path)
        for name in exports(path):
            print(' ', name)
