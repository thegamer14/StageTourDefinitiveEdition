#!/usr/bin/env python3
"""Encrypt and decrypt STAGE TOUR package files (songs.pac format).

This is the recovered cipher from AssetLoading.dll. See
ModKit/PacExtract/README.md for the full description.

Song file (chart or audio):
  file_md5 = MD5(plain file)
  id_hash  = node id hash (16 bytes)
  asset    = the song's album-art PNG
  pb_salt  = file_md5 XOR id_hash
  IV       = id_hash

Manifest (mask is null in the native call):
  file_md5 = MD5(plain manifest)
  pb_salt  = file_md5
  IV       = MANIFEST_IV (package-level id hash)
  asset    = default package art (the 447895-byte PNG, MD5 from header[8:24])

Key:
  offset = (sum(pb_salt) * (len(asset) - 1024)) >> 12
  slice  = asset[offset:offset+1024]
  W = nibble_swap(FIXED8) + nibble_swap(SHA256(slice)) + FIXED32
      + nibble_swap(MAGIC_LE || VERSION_LE)
  password = W.hex().upper().encode('ascii')
  key = PBKDF2-HMAC-SHA256(password, pb_salt, 10000, 32)[:16]
"""
import hashlib
import json
import re
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MAGIC = 0x63705453
VERSION = 0x018E488D
FIXED8 = bytes.fromhex('27766227BC732A41')
FIXED32 = bytes.fromhex(
    '4A04DA352A53E91B73867A203285E1CA'
    '6BD4E1BEF9F7328809207930E58189F9')
MANIFEST_IV = bytes.fromhex('278f196f2c802b8fc1e119965b68fceb')


def nibble_swap(data):
    return bytes(((x & 0x0F) << 4) | (x >> 4) for x in data)


def derive_key(pb_salt, asset, iv):
    """Return the 16-byte AES key for this pb_salt and asset."""
    offset = (sum(pb_salt) * (len(asset) - 1024)) >> 12
    piece = asset[offset:offset + 1024]
    if len(piece) != 1024:
        raise ValueError('asset is too small')
    blob = (nibble_swap(FIXED8) + nibble_swap(hashlib.sha256(piece).digest())
            + FIXED32 + nibble_swap(struct.pack('<II', MAGIC, VERSION)))
    password = blob.hex().upper().encode('ascii')
    return hashlib.pbkdf2_hmac('sha256', password, pb_salt, 10000, 32)[:16]


def decrypt_song(cipher, file_md5, id_hash, asset):
    pb_salt = bytes(a ^ b for a, b in zip(file_md5, id_hash))
    key = derive_key(pb_salt, asset, id_hash)
    dec = Cipher(algorithms.AES(key), modes.CBC(id_hash)).decryptor()
    out = dec.update(cipher) + dec.finalize()
    pad = out[-1] if out else 0
    if pad < 1 or pad > 16 or out[-pad:] != bytes([pad]) * pad:
        raise ValueError('bad padding')
    return out[:-pad]


def encrypt_song(plain, id_hash, asset):
    """Return (file_md5, cipher) for a plain chart or audio bank."""
    file_md5 = hashlib.md5(plain).digest()
    pb_salt = bytes(a ^ b for a, b in zip(file_md5, id_hash))
    key = derive_key(pb_salt, asset, id_hash)
    pad = 16 - (len(plain) % 16)
    data = plain + bytes([pad]) * pad
    enc = Cipher(algorithms.AES(key), modes.CBC(id_hash)).encryptor()
    return file_md5, enc.update(data) + enc.finalize()


def manifest_key(plain_md5, asset):
    key = derive_key(plain_md5, asset, MANIFEST_IV)
    return key


def encrypt_manifest(plain, asset):
    """Return (plain_md5, cipher) for the plain manifest bytes."""
    plain_md5 = hashlib.md5(plain).digest()
    key = manifest_key(plain_md5, asset)
    pad = 16 - (len(plain) % 16)
    data = plain + bytes([pad]) * pad
    enc = Cipher(algorithms.AES(key), modes.CBC(MANIFEST_IV)).encryptor()
    return plain_md5, enc.update(data) + enc.finalize()


def decrypt_manifest(cipher, plain_md5, asset):
    key = manifest_key(plain_md5, asset)
    dec = Cipher(algorithms.AES(key), modes.CBC(MANIFEST_IV)).decryptor()
    out = dec.update(cipher) + dec.finalize()
    pad = out[-1] if out else 0
    if pad < 1 or pad > 16 or out[-pad:] != bytes([pad]) * pad:
        raise ValueError('bad padding')
    return out[:-pad]


def find_block(raw, song_id):
    """Return (start, end) byte offsets of a song's {...} object in manifest text.

    Accepts JSON-escaped keys too (the template writes '+' as '\\u002B').
    """
    key = ('"%s": {' % song_id).encode('utf-8')
    start = raw.find(key)
    if start < 0:
        start = -1
        for match in re.finditer(rb'"((?:[^"\\]|\\.)*)"\s*:\s*\{', raw):
            try:
                decoded = json.loads(b'"' + match.group(1) + b'"')
            except Exception:
                continue
            if decoded == song_id:
                start = match.start()
                break
    if start < 0:
        raise KeyError('song block not found: ' + song_id)
    i = raw.find(b'{', start)
    depth = 0
    in_string = False
    escaped = False
    while i < len(raw):
        c = raw[i:i + 1]
        if in_string:
            if escaped:
                escaped = False
            elif c == b'\\':
                escaped = True
            elif c == b'"':
                in_string = False
        else:
            if c == b'"':
                in_string = True
            elif c == b'{':
                depth += 1
            elif c == b'}':
                depth -= 1
                if depth == 0:
                    return start, i + 1
        i += 1
    raise ValueError('unclosed song block: ' + song_id)
