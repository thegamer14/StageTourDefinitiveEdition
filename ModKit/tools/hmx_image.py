#!/usr/bin/env python3
"""Decode Harmonix HMX texture files used for Rock Band album art.

Rock Band packages store album covers as .png_xbox or .png_ps3 files: a
32-byte HMX header followed by DXT1 or DXT3 compressed blocks for the main
image. The Xbox variant stores 16-bit color words big-endian and swaps the
two row pairs inside each 4x4 block; the PS3 variant stores 16-bit color words
little-endian with rows in normal order. Mipmaps after the main image are
ignored.
"""
import os
import struct

EXTS = ('.png_xbox', '.png_ps3')

HEADER_SIZE = 32
FORMAT_DXT1 = 0x08
FORMAT_DXT3 = 0x18


def _header_info(header, file_size):
    """Return (width, height, format, block_size) or None if unsupported."""
    if len(header) < HEADER_SIZE:
        return None
    version = header[0]
    if version not in (1, 2):
        return None
    bpp = header[1]
    image_format = struct.unpack_from('<I', header, 2)[0]
    width, height = struct.unpack_from('<HH', header, 7)
    if width <= 0 or height <= 0 or width % 4 or height % 4:
        return None
    if (bpp, image_format) == (4, FORMAT_DXT1):
        block_size = 8
    elif (bpp, image_format) == (8, FORMAT_DXT3):
        block_size = 16
    else:
        return None
    blocks = (width // 4) * (height // 4)
    if file_size < HEADER_SIZE + blocks * block_size:
        return None
    return width, height, image_format, block_size


def is_hmx_file(path):
    """Return True when path is a supported .png_xbox/.png_ps3 texture."""
    try:
        size = os.path.getsize(path)
        with open(path, 'rb') as handle:
            header = handle.read(HEADER_SIZE)
    except OSError:
        return False
    return _header_info(header, size) is not None


def _rgb565(word):
    red = (word >> 11) & 0x1F
    green = (word >> 5) & 0x3F
    blue = word & 0x1F
    return (
        (red << 3) | (red >> 2),
        (green << 2) | (green >> 4),
        (blue << 3) | (blue >> 2),
    )


def _colors(c0, c1, dxt1):
    r0, g0, b0 = _rgb565(c0)
    r1, g1, b1 = _rgb565(c1)
    if not dxt1 or c0 > c1:
        c2 = ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3)
        c3 = ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3)
    else:
        c2 = ((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2)
        c3 = (0, 0, 0)
    return ((r0, g0, b0), (r1, g1, b1), c2, c3)


def decode_to_png(source, dest):
    """Decode an HMX .png_xbox/.png_ps3 texture and write a PNG to dest."""
    with open(source, 'rb') as handle:
        data = handle.read()
    info = _header_info(data[:HEADER_SIZE], len(data))
    if info is None:
        raise ValueError('unsupported or damaged HMX image')
    width, height, image_format, block_size = info
    dxt1 = image_format == FORMAT_DXT1
    xbox = not source.lower().endswith('.png_ps3')
    pixels = bytearray(width * height * 3)
    offset = HEADER_SIZE
    for block_y in range(height // 4):
        for block_x in range(width // 4):
            if image_format == FORMAT_DXT3:
                offset += 8  # explicit alpha, not used for opaque covers
            if xbox:
                c0 = (data[offset] << 8) | data[offset + 1]
                c1 = (data[offset + 2] << 8) | data[offset + 3]
            else:
                c0 = data[offset] | (data[offset + 1] << 8)
                c1 = data[offset + 2] | (data[offset + 3] << 8)
            rows = data[offset + 4:offset + 8]
            offset += 8
            palette = _colors(c0, c1, dxt1)
            for y in range(4):
                row = rows[(y ^ 1) if xbox else y]
                base = ((block_y * 4 + y) * width + block_x * 4) * 3
                for x in range(4):
                    red, green, blue = palette[(row >> (x * 2)) & 3]
                    pos = base + x * 3
                    pixels[pos] = red
                    pixels[pos + 1] = green
                    pixels[pos + 2] = blue
    try:
        from PIL import Image
    except ImportError:
        raise RuntimeError('Pillow is required to decode album art')
    image = Image.frombytes('RGB', (width, height), bytes(pixels))
    parent = os.path.dirname(dest)
    if parent:
        os.makedirs(parent, exist_ok=True)
    image.save(dest, 'PNG')
    return width, height
