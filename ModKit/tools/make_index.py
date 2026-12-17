#!/usr/bin/env python3
"""Write Mods/dump/songs_index.csv: one row per song and all of its files."""
import csv
import glob
import os
import struct

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
DUMP = os.path.join(ROOT, 'Mods', 'dump')


def chart_info(path):
    with open(path, 'rb') as f:
        data = f.read()
    chart_off, chart_len = struct.unpack_from('<QQ', data, 24)
    block = data[chart_off:chart_off + chart_len]
    ticks = struct.unpack_from('<I', block, 8)[0]
    pos, tracks = 20, 0
    while pos + 8 <= len(block):
        size = struct.unpack_from('<I', block, pos + 4)[0]
        tracks += 1
        pos += 8 + size
    return ticks, tracks, len(data)


def wav_seconds(path):
    with open(path, 'rb') as f:
        data = f.read(1024)
        if data[:4] != b'RIFF':
            return 0.0
        rate = block_align = 0
        pos = 12
        while pos + 8 <= len(data):
            kind = data[pos:pos + 4]
            length = struct.unpack_from('<I', data, pos + 4)[0]
            if kind == b'fmt ':
                rate = struct.unpack_from('<I', data, pos + 12)[0]
                block_align = struct.unpack_from('<H', data, pos + 20)[0]
            if kind == b'data':
                if rate and block_align:
                    return length / float(rate * block_align)
                return 0.0
            pos += 8 + length + (length & 1)
    return 0.0


def main():
    rows = []
    for chart in sorted(glob.glob(os.path.join(DUMP, 'charts', '*.stsg'))):
        song = os.path.splitext(os.path.basename(chart))[0]
        ticks, tracks, chart_bytes = chart_info(chart)
        art = os.path.join(DUMP, 'art', song + '.png')
        bank = os.path.join(DUMP, 'audio', song + '.fsb')
        folder = os.path.join(DUMP, 'stems', song)
        wavs = glob.glob(os.path.join(folder, '*.wav'))
        streams = 0
        if os.path.exists(bank):
            with open(bank, 'rb') as f:
                streams = struct.unpack_from('<I', f.read(12), 8)[0]
        seconds = max([wav_seconds(path) for path in wavs], default=0.0)
        rows.append({
            'id': song,
            'chart_bytes': chart_bytes,
            'chart_tracks': tracks,
            'chart_ticks': ticks,
            'art_bytes': os.path.getsize(art) if os.path.exists(art) else 0,
            'audio_bytes': os.path.getsize(bank) if os.path.exists(bank) else 0,
            'streams': streams,
            'stem_wavs': len(wavs),
            'stem_bytes': sum(os.path.getsize(path) for path in wavs),
            'seconds': round(seconds, 1),
            'stems_dir': os.path.relpath(folder, ROOT),
        })
    path = os.path.join(DUMP, 'songs_index.csv')
    with open(path, 'w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print('%d songs, %d stem WAVs, index: %s' % (
        len(rows), sum(row['stem_wavs'] for row in rows), path))


if __name__ == '__main__':
    main()
