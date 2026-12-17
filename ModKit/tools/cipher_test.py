#!/usr/bin/env python3
"""Check whether AssetLoading.Decrypt is symmetric.

If decrypt(cipher) == plain and decrypt(plain) == cipher, the mod can place an
encrypted bank that the game's streaming path decrypts to plain FSB5.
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
TABLE = 0xA210C

os.add_dll_directory(ROOT)
os.add_dll_directory(PLUG)
lib = ctypes.WinDLL(os.path.join(PLUG, 'AssetLoading.dll'))
_decrypt = lib.Decrypt
_decrypt.restype = ctypes.c_bool
_decrypt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_int),
                     ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                     ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]


def decrypt(data, hash16, id_hash, asset):
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    salt = (ctypes.c_ubyte * 32).from_buffer_copy(hash16 + b'\0' * 16)
    iv = (ctypes.c_ubyte * 32).from_buffer_copy(id_hash + hash16)
    art = (ctypes.c_ubyte * len(asset)).from_buffer_copy(asset) if asset else None
    out_len = ctypes.c_int(0)
    cancel = ctypes.c_bool(False)
    ok = _decrypt(buf, len(data), ctypes.byref(out_len), salt, iv, iv, art, len(asset),
                  MAGIC, VERSION, ctypes.byref(cancel))
    return bool(ok), bytes(buf[:max(0, out_len.value)])


def table():
    rows = {}
    with open(PAC, 'rb') as f:
        f.seek(TABLE)
        count = struct.unpack('<I', f.read(4))[0]
        for _ in range(count):
            n = f.read(1)[0]
            song = f.read(n).decode()
            art = f.read(16)
            chart = f.read(16)
            cp, cl = struct.unpack('<QI', f.read(12))
            audio = f.read(16)
            ap, al = struct.unpack('<QI', f.read(12))
            rows[song] = dict(art=art.hex(), chart=chart.hex(), audio=audio.hex(),
                              cp=cp, cl=cl, ap=ap, al=al)
    return rows


def id_hashes():
    out = {}
    for line in open(os.path.join(DUMP, 'idhashes.txt')):
        line = line.strip()
        if not line:
            continue
        song, value = line.split()
        out[song] = bytes.fromhex(value)
    return out


def main(song):
    row = table()[song]
    ids = id_hashes()
    art_path = os.path.join(DUMP, 'assets', song + '.png')
    asset = open(art_path, 'rb').read()
    with open(PAC, 'rb') as f:
        f.seek(row['ap'])
        cipher = f.read(row['al'])
    salt = bytes.fromhex(row['audio'])
    idh = ids[song]
    print(song, 'cipher', len(cipher), 'cipher md5', hashlib.md5(cipher).hexdigest())
    ok, plain = decrypt(cipher, salt, idh, asset)
    print('decrypt ok', ok, 'len', len(plain), 'head', plain[:4],
          'md5', hashlib.md5(plain).hexdigest(), 'want', salt.hex())
    ok2, again = decrypt(plain, salt, idh, asset)
    print('encrypt ok', ok2, 'len', len(again), 'roundtrip equal', again == cipher)
    if len(again) == len(cipher):
        diff = sum(1 for a, b in zip(again, cipher) if a != b)
        print('byte diffs', diff)


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'muse_starlight')
