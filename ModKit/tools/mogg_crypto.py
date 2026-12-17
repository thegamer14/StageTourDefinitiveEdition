#!/usr/bin/env python3
"""Decrypt Rock Band encrypted MOGG audio for the converter.

Supported MOGG versions are 0x0B (Rock Band 1 / old C3 customs), 0x0C and
0x0D (Rock Band 2 era), 0x0E (LEGO / Green Day era), 0x0F (Rock Band
Network) and 0x10 (Rock Band 3). Version 0x0A is an unencrypted MOGG and is
handled by con_file.py. Version 0x11 (Rock Band 4 era) is not supported.

The decryption schedule and constants are adapted from the Nautilus MOGG
reader (MIT License, Copyright (c) 2013-2026 Nemo), with attribution to
maxton's MakeMogg for the 0x0B format. See THIRD-PARTY-NOTICES.txt and the
license files in licenses/.
"""
import operator
import os
import struct

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

MOGG_VERSIONS = (0x0B, 0x0C, 0x0D, 0x0E, 0x0F, 0x10)
MOGG_0B_KEY = bytes.fromhex('37b2e2b91c74fa9e388108ea3623dbe4')
MOGG_HV_KEYS = {
    0x0C: bytes.fromhex('01220038d201788bddcdd0f0fe3e247f'),
    0x0D: bytes.fromhex('01220038d201788bddcdd0f0fe3e247f'),
    0x0E: bytes.fromhex('5173ade5b399b861581af9b81ea7bebf'),
    0x0F: bytes.fromhex('c6229430d83c841408737cf223f6eb5a'),
    0x10: bytes.fromhex('021a83f397e9d4b80674146b304c0091'),
}

# 12 hidden 32-byte keys; versions 0x0C to 0x10 pick one of indices 6 to 11.
HIDDEN_KEYS = (
    bytes.fromhex('7f955b9d94ba12f1d75a67d9164528dd615555af2391d60a3a428118b4f7f304'),
    bytes.fromhex('78965d9292b047ac8f5b6ddc1c417eda6a5553af20c8dc0a6643dd1cb2a5a40c'),
    bytes.fromhex('7e925c9390ed4aad8b0736d31041788f600855a826cfd00f65118445b1a0fa57'),
    bytes.fromhex('79970b9092b044ad8a0e60d914117e8d355d5cfb219cd30e3240d148b8a7a10d'),
    bytes.fromhex('28c35d97c1ec42f1dc5d37da1447798a325c54f2729dd30d674cd649b4a2f350'),
    bytes.fromhex('28965e95c5e945ad8a5d648e17402e87365806fd7590d05f3a40d44cb0f7a704'),
    bytes.fromhex('2c9601969bbc15a6de0e658d17472fdd635455af76ca845f6244804ab3f4f40c'),
    bytes.fromhex('7ec40ec69aeb43a0db0a64df1c422489635c55f37190dc5d6040d14db2a3a70d'),
    bytes.fromhex('2c9a0b909abe47a7885a6ddf131d2e8b605e55f2749cd70e6040801cb7a1f402'),
    bytes.fromhex('28965b95c1e940a38f0c32df431d248d610954ab279ad3586016844fb3a4f30d'),
    bytes.fromhex('259308c09abd10a2d609608f111d7a8f630b5df221ecd70862408449b0adf207'),
    bytes.fromhex('29c30c9696eb10a0da5932d3174125dc630804ae77cb845a604ddd45b5f4a005'),
)
TRANSFORM = bytes.fromhex(
    '39a2bf537d881d033538a3804524eeca256da5c265a99473e574eb54e5953f1c')

# One round of the key reveal shuffle, repeated 14 times.
SHUFFLE_PAIRS = (
    (19, 2), (22, 1), (23, 6), (26, 5), (27, 10), (30, 9), (31, 14), (2, 13),
    (3, 18), (6, 17), (7, 22), (10, 21), (11, 26), (14, 25), (15, 30), (18, 29),
    (29, 2), (28, 3), (25, 6), (24, 7), (21, 10), (20, 11), (17, 14), (16, 15),
    (13, 18), (12, 19), (9, 22), (8, 23), (5, 26), (4, 27), (1, 30), (0, 31),
    (16, 2), (28, 3), (12, 6), (24, 7), (8, 10), (20, 11), (4, 14), (16, 15),
    (0, 18), (12, 19), (28, 22), (8, 23), (24, 26), (4, 27), (20, 30), (0, 31),
    (29, 2), (15, 3), (25, 6), (11, 7), (21, 10), (7, 11), (17, 14), (3, 15),
    (13, 18), (31, 19), (9, 22), (27, 23), (5, 26), (23, 27), (1, 30), (19, 31),
    (29, 21), (28, 3), (25, 25), (24, 7), (21, 29), (20, 11), (17, 1), (16, 15),
    (13, 5), (12, 19), (9, 9), (8, 23), (5, 13), (4, 27), (1, 17), (0, 31),
    (29, 2), (28, 22), (25, 6), (24, 26), (21, 10), (20, 30), (17, 14), (16, 2),
    (13, 18), (12, 6), (9, 22), (8, 10), (5, 26), (4, 14), (1, 30), (0, 18),
)

CHUNK = 1024 * 1024


class MoggError(Exception):
    pass


def _u32le(data, pos):
    return struct.unpack_from('<I', data, pos)[0]


def mogg_version(header):
    """Return the MOGG format version from a header prefix, or None."""
    if len(header) < 4:
        return None
    version = _u32le(header, 0)
    if version > 0x11 and 0x0B <= header[0] <= 0x11:
        version = header[0]
    return version


def _u64le(data, pos):
    return struct.unpack_from('<Q', data, pos)[0]


def _lcg(x):
    return (x * 0x19660D + 0x3C6EF35F) & 0xFFFFFFFF


def _rotl(value, bits):
    return ((value << bits) | (value >> (8 - bits))) & 0xFF


def _rotr(value, bits):
    return ((value >> bits) | (value << (8 - bits))) & 0xFF


def _o_func(a1, a2, op):
    """Apply one of the 64 key-grinder byte operations."""
    if op == 0:
        result = a2 + _rotr(a1, 1 if a2 == 0 else 0)
    elif op == 1:
        result = a2 + _rotr(a1, 3)
    elif op == 2:
        result = a2 + _rotl(a1, 1)
    elif op == 3:
        result = a2 ^ ((a1 >> (a2 & 7)) | ((a1 << ((-a2) & 7)) & 0xFF))
    elif op == 4:
        result = a2 ^ _rotl(a1, 4)
    elif op == 5:
        result = a2 + (a2 ^ _rotr(a1, 3))
    elif op == 6:
        result = a2 + _rotl(a1, 2)
    elif op == 7:
        result = a2 + (1 if a1 == 0 else 0)
    elif op == 8:
        result = a2 ^ _rotr(a1, 1 if a2 == 0 else 0)
    elif op == 9:
        result = a2 ^ (a2 + _rotl(a1, 3))
    elif op == 10:
        result = a2 + _rotl(a1, 3)
    elif op == 11:
        result = a2 + _rotl(a1, 4)
    elif op == 12:
        result = a1 ^ a2
    elif op == 13:
        result = a2 ^ (1 if a1 == 0 else 0)
    elif op == 14:
        result = a2 ^ (a2 + _rotr(a1, 3))
    elif op == 15:
        result = a2 ^ _rotl(a1, 3)
    elif op == 16:
        result = a2 ^ _rotl(a1, 2)
    elif op == 17:
        result = a2 + (a2 ^ _rotl(a1, 3))
    elif op == 18:
        result = a2 + (a1 ^ a2)
    elif op == 19:
        result = a1 + a2
    elif op == 20:
        result = a2 ^ _rotr(a1, 3)
    elif op == 21:
        result = a2 ^ (a1 + a2)
    elif op == 22:
        result = _rotr(a1, 1 if a2 == 0 else 0)
    elif op == 23:
        result = a2 + _rotr(a1, 1)
    elif op == 24:
        result = (a1 >> (a2 & 7)) | (a1 << ((-a2) & 7))
    elif op == 25:
        result = 0x80 if (a1 == 0 and a2 == 0) else (0x01 if a1 == 0 else 0)
    elif op == 26:
        result = a2 + _rotr(a1, 2)
    elif op == 27:
        result = a2 ^ _rotr(a1, 1)
    elif op == 28:
        return _o_func((~a1) & 0xFF, a2, 24)
    elif op == 29:
        result = a2 ^ _rotr(a1, 2)
    elif op == 30:
        result = a2 + ((a1 >> (a2 & 7)) | ((a1 << ((-a2) & 7)) & 0xFF))
    elif op == 31:
        result = a2 ^ _rotl(a1, 1)
    elif op == 32:
        result = ((((a1 << 8) | 0xAA | ((~a1) & 0xFF)) >> 4) ^ a2)
    elif op == 33:
        result = (((((~a1) & 0xFF) | (a1 << 8)) >> 3) ^ a2)
    elif op == 34:
        result = (((((a1 << 8) ^ 0xFF00) | a1) >> 2) ^ a2)
    elif op == 35:
        result = ((((a1 ^ 0x5C) | (a1 << 8)) >> 5) ^ a2)
    elif op == 36:
        result = (((((a1 << 8) | 0x65) | (a1 ^ 0x3C)) >> 2) ^ a2)
    elif op == 37:
        result = ((((a1 ^ 0x36) | (a1 << 8)) >> 2) ^ a2)
    elif op == 38:
        result = ((((a1 ^ 0x36) | (a1 << 8)) >> 4) ^ a2)
    elif op == 39:
        result = ((((a1 ^ 0x5C) | (a1 << 8) | 0x36) >> 1) ^ a2)
    elif op == 40:
        result = (((((~a1) & 0xFF) | (a1 << 8)) >> 5) ^ a2)
    elif op == 41:
        result = (((((~a1) << 8) | a1) >> 6) ^ a2)
    elif op == 42:
        result = ((((a1 ^ 0x5C) | (a1 << 8)) >> 3) ^ a2)
    elif op == 43:
        result = ((((a1 ^ 0x3C) | 0x65 | (a1 << 8)) >> 5) ^ a2)
    elif op == 44:
        result = ((((a1 ^ 0x36) | (a1 << 8)) >> 1) ^ a2)
    elif op == 45:
        result = ((((a1 ^ 0x65) | (a1 << 8) | 0x3C) >> 6) ^ a2)
    elif op == 46:
        result = ((((a1 ^ 0x5C) | (a1 << 8)) >> 2) ^ a2)
    elif op == 47:
        result = (((((a2 ^ 0xAA) | (a2 << 8) | 0xFF) >> 3) ^ a1))
    elif op == 48:
        result = ((((a1 ^ 0x63) | (a1 << 8) | 0x5C) >> 6) ^ a2)
    elif op == 49:
        result = ((((a1 ^ 0x5C) | (a1 << 8) | 0x36) >> 7) ^ a2)
    elif op == 50:
        result = ((((a1 ^ 0x5C) | (a1 << 8)) >> 6) ^ a2)
    elif op == 51:
        result = (((((a1 << 8) ^ 0xFF00) | a1) >> 3) ^ a2)
    elif op == 52:
        result = (((((~a1) & 0xFF) | (a1 << 8)) >> 6) ^ a2)
    elif op == 53:
        result = (((((a1 << 8) ^ 0xFF00) | a1) >> 5) ^ a2)
    elif op == 54:
        result = ((((a1 ^ 0x3C) | 0x65 | (a1 << 8)) >> 4) ^ a2)
    elif op == 55:
        result = ((((a1 ^ 0x63) | (a1 << 8) | 0x5C) >> 3) ^ a2)
    elif op == 56:
        result = ((((a1 ^ 0x63) | (a1 << 8) | 0x5C) >> 5) ^ a2)
    elif op == 57:
        result = ((((a1 ^ 0xAF) | (a1 << 8) | 0xFA) >> 5) ^ a2)
    elif op == 58:
        result = ((((a1 ^ 0x5C) | (a1 << 8) | 0x36) >> 5) ^ a2)
    elif op == 59:
        result = ((((a1 ^ 0x5C) | (a1 << 8) | 0x36) >> 3) ^ a2)
    elif op == 60:
        result = ((((a1 ^ 0x36) | (a1 << 8)) >> 3) ^ a2)
    elif op == 61:
        result = ((((a1 ^ 0x63) | (a1 << 8) | 0x5C) >> 4) ^ a2)
    elif op == 62:
        result = ((((a1 ^ 0xFF) | (a1 << 8) | 0xAF) >> 6) ^ a2)
    elif op == 63:
        result = (((((~a1) & 0xFF) | (a1 << 8)) >> 2) ^ a2)
    else:
        raise MoggError('unknown key grinder operation %d' % op)
    return result & 0xFF


def _swap_pairs(buf, pairs):
    for i, j in pairs:
        buf[i], buf[j] = buf[j], buf[i]


def reveal_key(hidden_key):
    """Unshuffle a 32-byte hidden key and XOR it with the transform bytes."""
    buf = bytearray(hidden_key)
    for _ in range(14):
        _swap_pairs(buf, SHUFFLE_PAIRS)
    return bytes(a ^ b for a, b in zip(buf, TRANSFORM))


def _hex_to_bytes(ascii_hex):
    try:
        return bytes.fromhex(ascii_hex.decode('ascii'))
    except (UnicodeDecodeError, ValueError):
        raise MoggError('invalid hidden key text')


def _grind_array(magic_a, magic_b, key_bytes, new_crypt):
    hashmap_5 = []
    a1 = magic_a
    for _ in range(256):
        hashmap_5.append((a1 & 0xFF) >> 3)
        a1 = _lcg(a1)
    hashmap_6 = []
    a1 = magic_b
    for _ in range(256):
        hashmap_6.append(((a1 & 0xFF) >> 2) & 0x3F)
        a1 = _lcg(a1)

    seed_b = 0x303F if magic_b == 0 else magic_b
    seed_a = magic_a
    used = bytearray(64)
    ops = bytearray(64)
    for i in range(32):
        while True:
            seed_b = _lcg(seed_b)
            op = (seed_b >> 2) & 0x1F
            if not used[op]:
                break
        ops[i] = op
        used[op] = 1
    if new_crypt:
        for i in range(32, 64):
            while True:
                seed_a = _lcg(seed_a)
                op = ((seed_a >> 2) & 0x1F) + 32
                if not used[op]:
                    break
            ops[i] = op
            used[op] = 1
        lookup = hashmap_6
    else:
        lookup = hashmap_5

    bar = bytearray(key_bytes)
    for j in range(16):
        ix = 0
        value = bar[j]
        for _ in range(8):
            op = ops[lookup[bar[ix]]]
            value = _o_func(value, bar[ix + 1], op)
            ix += 2
        bar[j] = value
    return bytes(bar)


def _aes_ecb_decrypt_block(key, block):
    decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return decryptor.update(block) + decryptor.finalize()


def derive_key(version, header, key_start):
    """Return the 16-byte CTR key for MOGG version 0x0B to 0x10."""
    if version == 0x0B:
        return MOGG_0B_KEY
    hv_key = MOGG_HV_KEYS.get(version)
    if hv_key is None:
        raise MoggError('unsupported MOGG version 0x%02X' % version)
    if key_start + 72 > len(header):
        raise MoggError('truncated MOGG key block')
    # Bytes at key_start+16.. are the 56-byte structure: magic_a at +16,
    # magic_b at +24, encrypted key mask at +48, key index at +64.
    file_key = _aes_ecb_decrypt_block(hv_key, bytes(header[key_start + 48:key_start + 64]))
    magic_a = _u32le(header, key_start + 16)
    magic_b = _u32le(header, key_start + 24)
    table_index = _u64le(header, key_start + 64) % 6 + 6
    hidden = HIDDEN_KEYS[table_index]
    revealed = reveal_key(hidden)
    bar = _hex_to_bytes(revealed)
    ground = _grind_array(magic_a, magic_b, bar, version >= 0x0E)
    return bytes(a ^ b for a, b in zip(ground, file_key))


def _keystream_chunk(encryptor, nonce_int, block_index, count):
    blocks = (count + 15) // 16
    start = (nonce_int + block_index) & ((1 << 128) - 1)
    low = start & 0xFFFFFFFFFFFFFFFF
    high = start >> 64
    counters = bytearray(blocks * 16)
    for i in range(blocks):
        struct.pack_into('<QQ', counters, i * 16, low, high)
        low += 1
        if low > 0xFFFFFFFFFFFFFFFF:
            low = 0
            high = (high + 1) & 0xFFFFFFFFFFFFFFFF
    return encryptor.update(counters)


def decrypt_stream(source_handle, dest_handle, key, nonce, ogg_offset):
    """XOR an encrypted MOGG payload with its AES-CTR keystream."""
    source_handle.seek(0, os.SEEK_END)
    size = source_handle.tell()
    if ogg_offset >= size:
        raise MoggError('MOGG audio offset is past the end of the file')
    source_handle.seek(ogg_offset)
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    nonce_int = int.from_bytes(nonce, 'little')
    block_index = 0
    remaining = size - ogg_offset
    while remaining > 0:
        chunk = source_handle.read(min(CHUNK, remaining))
        if not chunk:
            raise MoggError('unexpected end of MOGG audio')
        stream = _keystream_chunk(encryptor, nonce_int, block_index, len(chunk))
        dest_handle.write(bytes(map(operator.xor, chunk, stream)))
        block_index += (len(chunk) + 15) // 16
        remaining -= len(chunk)
    encryptor.finalize()


def fix_hmxa_header(ogg_path, key_material, version):
    """Change a decrypted HMXA first page into a standard OggS page."""
    with open(ogg_path, 'r+b') as handle:
        head = handle.read(0x40)
        if len(head) < 0x18:
            raise MoggError('decrypted Ogg stream is too small')
        if head[:4] == b'OggS':
            return
        if head[:4] != b'HMXA':
            raise MoggError('decrypted data is not an Ogg stream')
        if version == 0x0B:
            magic_a = _u32le(head, 0)
            magic_b = _u32le(head, 8)
        else:
            if len(key_material) < 0x1C:
                raise MoggError('truncated MOGG key block')
            magic_a = _u32le(key_material, 0x10)
            magic_b = _u32le(key_material, 0x18)
        serial = int.from_bytes(head[0x0C:0x10], 'big')
        checksum = int.from_bytes(head[0x14:0x18], 'big')
        serial_key = _lcg(_lcg(magic_a ^ 0x5C5C5C5C))
        checksum_key = _lcg(magic_b ^ 0x36363636)
        handle.seek(0)
        handle.write(b'OggS')
        handle.seek(0x0C)
        handle.write((serial ^ serial_key).to_bytes(4, 'big'))
        handle.seek(0x14)
        handle.write((checksum ^ checksum_key).to_bytes(4, 'big'))
    with open(ogg_path, 'rb') as handle:
        if handle.read(4) != b'OggS':
            raise MoggError('decrypted data is not an Ogg stream')


def decrypt_mogg_file(source, dest):
    """Decrypt an encrypted MOGG file into an Ogg Vorbis file.

    Returns a dict with version, channels hint (1 byte key size) and
    ogg_offset. Raises MoggError when the file is unsupported or damaged.
    """
    source = os.path.abspath(source)
    dest = os.path.abspath(dest)
    try:
        with open(source, 'rb') as handle:
            handle.seek(0, os.SEEK_END)
            file_size = handle.tell()
            if file_size < 20:
                raise MoggError('file is too small')
            handle.seek(0)
            prefix = handle.read(20)
            ogg_offset = _u32le(prefix, 4)
            version = mogg_version(prefix)
            if version not in MOGG_VERSIONS:
                if version == 0x11:
                    raise MoggError('Rock Band 4 MOGG audio (type 0x11) is not supported')
                if version is None:
                    raise MoggError('invalid MOGG header')
                raise MoggError('unsupported encrypted MOGG version 0x%02X' % version)
            entries = _u32le(prefix, 16)
            key_start = 20 + entries * 8
            key_size = 16 if version == 0x0B else 72
            if entries > 0x100000:
                raise MoggError('invalid MOGG map entry count')
            if key_start + key_size > file_size:
                raise MoggError('MOGG header is cut off')
            if ogg_offset < key_start + key_size or ogg_offset >= file_size:
                raise MoggError('MOGG audio offset is invalid')
            handle.seek(0)
            header = handle.read(key_start + key_size)
            key_material = header[key_start:key_start + key_size]
            nonce = key_material[:16]
            key = derive_key(version, header, key_start)
            with open(dest, 'wb') as out:
                decrypt_stream(handle, out, key, nonce, ogg_offset)
        fix_hmxa_header(dest, key_material, version)
    except MoggError:
        try:
            if os.path.isfile(dest):
                os.remove(dest)
        except OSError:
            pass
        raise
    except Exception as exc:
        try:
            if os.path.isfile(dest):
                os.remove(dest)
        except OSError:
            pass
        raise MoggError(str(exc))
    return {
        'version': version,
        'ogg_offset': ogg_offset,
        'key_size': len(key_material),
    }
