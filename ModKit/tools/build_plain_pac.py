#!/usr/bin/env python3
"""Build Mods/songs_plain.pac: a copy of songs.pac with The Search's plain
chart appended at the end.  The runtime bank is the host bank, nf_bank_host.fsb.

The mod patches AssetLoading.Decrypt so that the plain chart can pass through
without decryption. Every other song keeps its own encrypted data.

Usage: python build_plain_pac.py [host_id]

Do not point the host row at the appended files. The game then finds a table
record that disagrees with its encoded manifest, loads no songs and reads no
file. The row must stay vanilla; the runtime node patch is the only part that
may point at the appended files.
"""
import hashlib
import os
import shutil
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PAC = os.path.join(ROOT, 'StageTour_Data', 'StreamingAssets', 'songs.pac')
OUT = os.path.join(ROOT, 'Mods', 'songs_plain.pac')
DUMP = os.path.join(ROOT, 'Mods', 'dump')
TABLE = 0xA210C
HOST = sys.argv[1] if len(sys.argv) > 1 else 'tut_D_B_1-Single_Pads'
CHART = os.path.join(DUMP, 'search_game.stsg')


def align(value, step=16):
    return (value + step - 1) // step * step


def find_row(f, host):
    f.seek(TABLE)
    count = struct.unpack('<I', f.read(4))[0]
    for _ in range(count):
        at = f.tell()
        length = f.read(1)[0]
        song = f.read(length).decode('utf-8')
        if song == host:
            return at, at + 1 + length
        f.read(16 + 16 + 12 + 16 + 12)
    raise SystemExit('host row not found: ' + host)


def main():
    chart = open(CHART, 'rb').read()
    if chart[:4] != b'STSG':
        raise SystemExit('bad chart file')

    # The album art sits between byte 56 and the chart block.
    art_off = struct.unpack_from('<Q', chart, 24)[0]
    art = chart[56:art_off]
    if art[:8] != b'\x89PNG\r\n\x1a\n':
        raise SystemExit('no PNG in the chart prefix')

    size = os.path.getsize(PAC)
    chart_pos = align(size)
    end = chart_pos + len(chart)
    print('pac', size, 'chart', chart_pos, len(chart), 'end', end, 'bank host')

    if not os.path.exists(OUT) or os.path.getsize(OUT) != end:
        print('copying', PAC, 'to', OUT)
        shutil.copyfile(PAC, OUT)
    with open(PAC, 'rb') as src, open(OUT, 'r+b') as f:
        # Keep the vanilla header, manifest and song table. The game rejects
        # a changed host row or a plain manifest and hides every song.
        src.seek(8); f.seek(8); f.write(src.read(32))
        src.seek(40); f.seek(40); f.write(src.read(4))
        src.seek(44); f.seek(44); f.write(src.read(663776))
        at_src, field_src = find_row(src, HOST)
        src.seek(field_src)
        row = src.read(72)
        at_dst, field_dst = find_row(f, HOST)
        f.seek(field_dst)
        f.write(row)

        f.seek(chart_pos)
        f.write(chart)

    with open(OUT, 'rb') as f:
        at, field = find_row(f, HOST)
        f.seek(field)
        art_md5 = f.read(16)
        chart_md5 = f.read(16)
        cp, cl = struct.unpack('<QI', f.read(12))
        audio_md5 = f.read(16)
        ap, al = struct.unpack('<QI', f.read(12))
        f.seek(chart_pos)
        head = f.read(4)
    print('host row kept vanilla:', cp, cl, ap, al)
    print('appended chart', chart_pos, len(chart), head, 'bank from host')
    print('ok:', head == b'STSG', os.path.getsize(OUT) == end)
    print('out size', os.path.getsize(OUT))


if __name__ == '__main__':
    main()
