#!/usr/bin/env python3
"""Build the embedded key table for PacExtract from the dumped game data.

The standalone PacExtract app needs only songs.pac.  It carries a small key
table (one id hash and two 1024-byte asset slices for each song) as an embedded
resource.  This script builds that table from:

  - the plaintext song table in songs.pac
  - Mods/dump/idhashes.txt (node id hashes)
  - Mods/dump/assets/<song>.png (the game decryption asset images)

For a file, the asset slice offset is:

    pb_salt = file_md5 XOR id_hash
    offset  = (sum(pb_salt bytes) * (asset_length - 1024)) >> 12

Output: ModKit/PacExtract/keys.bin

Format:
  4 bytes   "STPK"
  u32       version (1)
  u32       song count
  per song:
    u8        id length
    bytes     id (UTF-8)
    16 bytes  id hash
    1024 bytes chart asset slice
    1024 bytes audio asset slice
"""
import os
import struct

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
PAC = os.path.join(ROOT, 'StageTour_Data', 'StreamingAssets', 'songs.pac')
DUMP = os.path.join(ROOT, 'Mods', 'dump')
ASSETS = os.path.join(DUMP, 'assets')
OUT = os.path.join(ROOT, 'ModKit', 'PacExtract', 'keys.bin')
TABLE_OFFSET = 0xA210C
SLICE = 1024


def read_song_table():
    rows = []
    with open(PAC, 'rb') as f:
        f.seek(TABLE_OFFSET)
        count = struct.unpack('<I', f.read(4))[0]
        for _ in range(count):
            name_length = f.read(1)[0]
            song = f.read(name_length).decode('utf-8')
            f.read(16)  # album art MD5
            chart_md5 = f.read(16)
            f.read(12)  # chart offset and length
            audio_md5 = f.read(16)
            f.read(12)  # audio offset and length
            rows.append({'id': song, 'chart_md5': chart_md5, 'audio_md5': audio_md5})
    return rows


def load_id_hashes():
    result = {}
    path = os.path.join(DUMP, 'idhashes.txt')
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        song, value = line.split()
        result[song] = bytes.fromhex(value)
    return result


def asset_slice(asset, file_md5, id_hash):
    pb_salt = bytes(a ^ b for a, b in zip(file_md5, id_hash))
    total = sum(pb_salt)
    offset = (total * (len(asset) - SLICE)) >> 12
    if offset < 0 or offset + SLICE > len(asset):
        raise ValueError('slice offset %d outside asset of %d bytes' % (offset, len(asset)))
    return asset[offset:offset + SLICE]


def main():
    rows = read_song_table()
    ids = load_id_hashes()
    entries = []
    problems = []
    for row in rows:
        song = row['id']
        id_hash = ids.get(song)
        if id_hash is None or len(id_hash) != 16:
            problems.append('%s: missing id hash' % song)
            continue
        asset_path = os.path.join(ASSETS, song + '.png')
        if not os.path.exists(asset_path):
            problems.append('%s: missing asset' % song)
            continue
        asset = open(asset_path, 'rb').read()
        if len(asset) <= SLICE:
            problems.append('%s: asset too small' % song)
            continue
        name = song.encode('utf-8')
        if len(name) > 255:
            problems.append('%s: id too long' % song)
            continue
        try:
            chart_slice = asset_slice(asset, row['chart_md5'], id_hash)
            audio_slice = asset_slice(asset, row['audio_md5'], id_hash)
        except ValueError as exc:
            problems.append('%s: %s' % (song, exc))
            continue
        entries.append(bytes([len(name)]) + name + id_hash + chart_slice + audio_slice)

    if problems:
        for problem in problems:
            print('BAD', problem)
        print('%d problems, key table not written' % len(problems))
        return 1

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    data = bytearray(b'STPK' + struct.pack('<II', 1, len(entries)))
    for entry in entries:
        data += entry
    with open(OUT, 'wb') as f:
        f.write(data)
    print('wrote %s: %d songs, %d bytes' % (OUT, len(entries), len(data)))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
