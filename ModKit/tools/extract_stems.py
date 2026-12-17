#!/usr/bin/env python3
"""Split a decrypted song bank into its FSB5 stems (WAV).

Usage: python extract_stems.py <song id or .fsb path> [output folder]

The bank must already be decrypted (Mods/dump/audio/<id>.fsb).
"""
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
VGM = os.path.join(os.path.dirname(__file__), 'vgmstream', 'vgmstream-cli.exe')


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    source = argv[1]
    if not source.lower().endswith('.fsb'):
        source = os.path.join(ROOT, 'Mods', 'dump', 'audio', source + '.fsb')
    if not os.path.exists(source):
        print('missing bank:', source)
        return 1
    song = os.path.splitext(os.path.basename(source))[0]
    out = argv[2] if len(argv) > 2 else os.path.join(ROOT, 'Mods', 'dump', 'stems', song)
    os.makedirs(out, exist_ok=True)
    command = [VGM, '-s', '1', '-S', '0', '-o', os.path.join(out, '?n.wav'), source]
    print(' '.join(command))
    return subprocess.call(command)


if __name__ == '__main__':
    raise SystemExit(main(sys.argv))
