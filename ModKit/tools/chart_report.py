#!/usr/bin/env python3
"""Check every decrypted STSG chart and write a completeness report."""
import glob
import os
import struct

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
CHARTS = os.path.join(ROOT, 'Mods', 'dump', 'charts')
REPORT = os.path.join(ROOT, 'Mods', 'dump', 'charts_report.txt')


def check(path):
    with open(path, 'rb') as f:
        data = f.read()
    if len(data) < 56 or data[:4] != b'STSG':
        return 'BAD container'
    header_size, album_len, chart_off, chart_len, extra_off, extra_len = \
        struct.unpack_from('<QQQQqQ', data, 8)
    if header_size != 56 or chart_off + chart_len > len(data):
        return 'BAD header'
    if data[56:60] != b'\x89PNG' or album_len < 8:
        return 'BAD album'
    block = data[chart_off:chart_off + chart_len]
    if block[:4] != b'STct' or len(block) < 20:
        return 'BAD chart'
    ticks = struct.unpack_from('<I', block, 8)[0]
    pos = 20
    tracks = 0
    while pos + 8 <= len(block):
        if block[pos:pos + 4] != b'STtk':
            return 'BAD track at %d' % pos
        size = struct.unpack_from('<I', block, pos + 4)[0]
        if pos + 8 + size > len(block):
            return 'BAD track size'
        tracks += 1
        pos += 8 + size
    if pos != len(block):
        return 'BAD tail'
    return 'ok tracks=%d ticks=%d chart=%d album=%d extra=%d' % (
        tracks, ticks, chart_len, album_len, extra_len)


def main():
    rows = []
    bad = 0
    for path in sorted(glob.glob(os.path.join(CHARTS, '*.stsg'))):
        song = os.path.splitext(os.path.basename(path))[0]
        status = check(path)
        if not status.startswith('ok'):
            bad += 1
        rows.append('%-55s %9d %s' % (song, os.path.getsize(path), status))
    with open(REPORT, 'w') as f:
        f.write('\n'.join(rows) + '\n')
    print('%d charts, %d bad, report: %s' % (len(rows), bad, REPORT))
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
