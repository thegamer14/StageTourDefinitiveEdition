#!/usr/bin/env python3
"""Decrypt every STAGE TOUR chart and song bank from songs.pac.

The keys come from the plaintext song table, the node id hashes dumped by the
plugin, and each song's album art. Charts already decrypted by the native hook
(Mods/dump/native/out_*.bin) are reused; audio is decrypted here with the
game's own AssetLoading.dll, which is the exact cipher the game uses.

Usage: python decrypt_pac.py [song id ...]   (no ids = all songs)
"""
import ctypes
import hashlib
import os
import struct
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
DUMP = os.path.join(ROOT, 'Mods', 'dump')
PAC = os.path.join(ROOT, 'StageTour_Data', 'StreamingAssets', 'songs.pac')
PLUG = os.path.join(ROOT, 'StageTour_Data', 'Plugins', 'x86_64')
MAGIC = 0x63705453
VERSION = 0x018E488D
TABLE_OFFSET = 0xA210C

os.add_dll_directory(ROOT)
os.add_dll_directory(PLUG)
lib = ctypes.WinDLL(os.path.join(PLUG, 'AssetLoading.dll'))
_decrypt = lib.Decrypt
_decrypt.restype = ctypes.c_bool
_decrypt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                     ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]


def md5(data):
    return hashlib.md5(data).digest()


def decrypt(cipher, hash16, id_hash, asset):
    """One file: salt = hash + pad, iv = idHash + hash, mask = iv."""
    buf = (ctypes.c_ubyte * len(cipher)).from_buffer_copy(cipher)
    salt = (ctypes.c_ubyte * 32).from_buffer_copy(hash16 + b'\0' * 16)
    iv = (ctypes.c_ubyte * 32).from_buffer_copy(id_hash + hash16)
    art = (ctypes.c_ubyte * len(asset)).from_buffer_copy(asset) if asset else None
    out_len = ctypes.c_int(0)
    cancel = ctypes.c_bool(False)
    ok = _decrypt(buf, len(cipher), ctypes.byref(out_len), salt, iv, iv, art, len(asset),
                  MAGIC, VERSION, ctypes.byref(cancel))
    return bool(ok), out_len.value, bytes(buf[:max(0, out_len.value)])


def read_song_table():
    """Read the plaintext song table that follows the encrypted manifest.

    The table's field names are historical: chartHash is the album-art MD5,
    audioHash is the chart MD5, and salt is the audio MD5.
    """
    rows = []
    with open(PAC, 'rb') as f:
        f.seek(TABLE_OFFSET)
        count = struct.unpack('<I', f.read(4))[0]
        for _ in range(count):
            name_length = f.read(1)[0]
            song = f.read(name_length).decode('utf-8')
            art_md5 = f.read(16).hex()
            chart_md5 = f.read(16).hex()
            chart_pos, chart_len = struct.unpack('<QI', f.read(12))
            audio_md5 = f.read(16).hex()
            audio_pos, audio_len = struct.unpack('<QI', f.read(12))
            rows.append({'id': song, 'chartHash': art_md5, 'audioHash': chart_md5,
                         'chartPos': chart_pos, 'chartLen': chart_len, 'salt': audio_md5,
                         'audioPos': audio_pos, 'audioLen': audio_len})
    return rows


def load_table():
    return {row['id']: row for row in read_song_table()}


def load_id_hashes():
    result = {}
    path = os.path.join(DUMP, 'idhashes.txt')
    if not os.path.exists(path):
        return result
    for line in open(path):
        line = line.strip()
        if not line:
            continue
        song, value = line.split()
        result[song] = bytes.fromhex(value)
    return result


def load_captures(rows):
    """Map chart hash -> native dump index, from the hook's call log."""
    by_hash = {r['audioHash'].upper(): (sid, r) for sid, r in rows.items()}
    captures = {}
    path = os.path.join(DUMP, 'native', 'calls.txt')
    if not os.path.exists(path):
        return captures
    for line in open(path):
        try:
            index = int(line.split(None, 1)[0])
            salt_hex = line.split('salt=', 1)[1].split()[0][:32]
        except (ValueError, IndexError):
            continue
        row = by_hash.get(salt_hex.upper())
        if row is None:
            continue
        song, _ = row
        captures[song] = index
    return captures


def chart_bytes(song, row, capture, id_hash, asset):
    """Return the decrypted STSG chart, from the capture or by decrypting now."""
    if capture is not None:
        path = os.path.join(DUMP, 'native', 'out_%04d.bin' % capture)
        if os.path.exists(path):
            data = open(path, 'rb').read()
            if data[:4] == b'STSG':
                return data
    cipher = read_pac(row['chartPos'], row['chartLen'])
    _, _, data = decrypt(cipher, bytes.fromhex(row['audioHash']), id_hash, asset)
    return data


def file_head(path):
    try:
        with open(path, 'rb') as f:
            return f.read(4)
    except OSError:
        return b''


def read_pac(position, length):
    with open(PAC, 'rb') as f:
        f.seek(position)
        return f.read(length)


def stsg_art(stsg):
    if stsg[:4] != b'STSG':
        return None
    offset = struct.unpack_from('<Q', stsg, 24)[0]
    if offset <= 56 or offset > len(stsg):
        return None
    return stsg[56:offset]


def main(argv):
    targets = set(argv[1:])
    part = int(os.environ.get('PART', '0'))
    parts = int(os.environ.get('PARTS', '1'))
    rows = load_table()
    ids = load_id_hashes()
    captures = load_captures(rows)
    dirs = {name: os.path.join(DUMP, name) for name in ('charts', 'audio', 'art')}
    for path in dirs.values():
        os.makedirs(path, exist_ok=True)

    report = []
    for index, (song, row) in enumerate(rows.items()):
        if parts > 1 and index % parts != part:
            continue
        if targets and song not in targets:
            continue
        id_hash = ids.get(song)
        art_path = os.path.join(DUMP, 'assets', song + '.png')
        if id_hash is None or not os.path.exists(art_path):
            report.append('SKIP %s (no id hash or art)' % song)
            continue
        asset = open(art_path, 'rb').read()
        audio_path = os.path.join(dirs['audio'], song + '.fsb')
        chart_path = os.path.join(dirs['charts'], song + '.stsg')
        if file_head(audio_path) == b'FSB5' and file_head(chart_path) == b'STSG':
            report.append('OK existing %s' % song)
            continue

        stsg = chart_bytes(song, row, captures.get(song), id_hash, asset)
        if stsg[:4] != b'STSG' or md5(stsg) != bytes.fromhex(row['audioHash']):
            report.append('FAIL chart %s' % song)
            continue
        open(os.path.join(dirs['charts'], song + '.stsg'), 'wb').write(stsg)
        art = stsg_art(stsg)
        if art and art[:8] == b'\x89PNG\r\n\x1a\n':
            open(os.path.join(dirs['art'], song + '.png'), 'wb').write(art)

        cipher = read_pac(row['audioPos'], row['audioLen'])
        ok, length, audio = decrypt(cipher, bytes.fromhex(row['salt']), id_hash, asset)
        if not ok or audio[:4] != b'FSB5' or md5(audio) != bytes.fromhex(row['salt']):
            report.append('FAIL audio %s ok=%s len=%d head=%s' % (song, ok, length, audio[:4]))
            continue
        open(os.path.join(dirs['audio'], song + '.fsb'), 'wb').write(audio)
        report.append('OK %s chart=%d audio=%d' % (song, len(stsg), len(audio)))
        print(report[-1], flush=True)

    out = os.path.join(DUMP, 'decrypt_report%s.txt' % ('' if parts == 1 else '_part%d' % part))
    with open(out, 'w') as f:
        f.write('\n'.join(report) + '\n')
    print('report:', out, flush=True)


if __name__ == '__main__':
    main(sys.argv)
