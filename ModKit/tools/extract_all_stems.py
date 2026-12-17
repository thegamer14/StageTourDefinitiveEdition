#!/usr/bin/env python3
"""Split every decrypted song bank into WAV stems with vgmstream.

Reads Mods/dump/audio/*.fsb, writes Mods/dump/stems/<song>/*.wav, checks that
the number of WAV files matches the FSB5 stream count, and writes a report.
"""
import glob
import os
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
AUDIO = os.path.join(ROOT, 'Mods', 'dump', 'audio')
STEMS = os.path.join(ROOT, 'Mods', 'dump', 'stems')
VGM = os.path.join(os.path.dirname(__file__), 'vgmstream', 'vgmstream-cli.exe')
WORKERS = int(os.environ.get('STEMS_WORKERS', '6'))


def stream_count(path):
    with open(path, 'rb') as f:
        head = f.read(12)
    if head[:4] != b'FSB5':
        return 0
    return struct.unpack_from('<I', head, 8)[0]


def wav_ok(path):
    """A complete WAV: RIFF size, fmt chunk, and data chunk all agree."""
    size = os.path.getsize(path)
    if size < 44:
        return False
    with open(path, 'rb') as f:
        head = f.read(12)
        if head[:4] != b'RIFF' or head[8:12] != b'WAVE':
            return False
        if struct.unpack_from('<I', head, 4)[0] + 8 != size:
            return False
        pos = 12
        has_fmt = False
        while pos + 8 <= size:
            f.seek(pos)
            chunk = f.read(8)
            kind = chunk[:4]
            length = struct.unpack_from('<I', chunk, 4)[0]
            if kind == b'fmt ':
                has_fmt = True
            if kind == b'data':
                return has_fmt and length > 0 and pos + 8 + length == size
            pos += 8 + length + (length & 1)
    return False


def wavs_ok(folder, expected):
    files = glob.glob(os.path.join(folder, '*.wav'))
    return len(files) == expected and all(wav_ok(path) for path in files)


def extract(fsb):
    song = os.path.splitext(os.path.basename(fsb))[0]
    expected = stream_count(fsb)
    out = os.path.join(STEMS, song)
    if expected == 0:
        return song, 0, 'BAD BANK'
    if wavs_ok(out, expected):
        return song, expected, 'skip'
    os.makedirs(out, exist_ok=True)
    result = subprocess.run(
        [VGM, '-s', '1', '-S', '0', '-o', os.path.join(out, '?n.wav'), fsb],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    if wavs_ok(out, expected):
        return song, expected, 'ok'
    return song, expected, 'FAIL ' + (result.stderr or result.stdout)[-300:]


def main():
    banks = sorted(glob.glob(os.path.join(AUDIO, '*.fsb')))
    if not banks:
        print('no banks in', AUDIO)
        return 1
    os.makedirs(STEMS, exist_ok=True)
    report = []
    done = 0
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = {pool.submit(extract, bank): bank for bank in banks}
        for future in as_completed(futures):
            song, expected, status = future.result()
            done += 1
            line = '%3d/%3d %-55s streams=%d %s' % (done, len(banks), song, expected, status)
            print(line, flush=True)
            report.append(line)
    path = os.path.join(ROOT, 'Mods', 'dump', 'stems_report.txt')
    with open(path, 'w') as f:
        f.write('\n'.join(report) + '\n')
    print('report:', path, flush=True)
    return 0


if __name__ == '__main__':
    sys.exit(main())
