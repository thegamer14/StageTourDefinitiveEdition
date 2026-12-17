#!/usr/bin/env python3
"""Restore the vanilla manifest and host row in songs_plain.pac.

The game rejects a plain manifest and a changed host row, and then hides every
song. This script puts the vanilla header, manifest and host row back. It leaves
the appended chart in place, so the mod can still read it. The bank stays at the
host slot.

Do not write a plain JSON manifest into the package.
"""
import os
import struct

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
VANILLA = os.path.join(ROOT, 'StageTour_Data', 'StreamingAssets', 'songs.pac')
PAC = os.path.join(ROOT, 'Mods', 'songs_plain.pac')
TABLE = 0xA210C
HOST = 'tut_D_B_1-Single_Pads'
MANIFEST_LENGTH = 663776


def find_row(f, host):
    f.seek(TABLE)
    count = struct.unpack('<I', f.read(4))[0]
    for _ in range(count):
        at = f.tell()
        length = f.read(1)[0]
        song = f.read(length).decode('utf-8')
        if song == host:
            return at, at + 1 + length
        f.read(72)
    raise SystemExit('host row not found: ' + host)


def main():
    if not os.path.exists(PAC):
        raise SystemExit('missing ' + PAC)
    with open(VANILLA, 'rb') as src, open(PAC, 'r+b') as dst:
        for offset, size in ((8, 32), (40, 4), (44, MANIFEST_LENGTH)):
            src.seek(offset)
            dst.seek(offset)
            dst.write(src.read(size))
        _, src_field = find_row(src, HOST)
        src.seek(src_field)
        row = src.read(72)
        _, dst_field = find_row(dst, HOST)
        dst.seek(dst_field)
        dst.write(row)
    print('restored vanilla header, manifest and host row in', PAC)


if __name__ == '__main__':
    main()
