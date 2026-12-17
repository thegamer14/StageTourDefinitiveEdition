#!/usr/bin/env python3
"""Pad an FSB5 bank with zeros to a fixed cipher length.

The game opens the bank with the length of a vanilla file, so the served
buffer must have that exact size. FMOD ignores the trailing zeros.

Usage: python pad_bank.py <in.fsb> <out.fsb> <length>
"""
import os
import struct
import sys

# The biggest vanilla audio pair, from song_table.json.
SHADOWSTRIKE_POS = 2884771840
SHADOWSTRIKE_LEN = 62284336


def main() -> None:
    if len(sys.argv) != 4:
        print("usage: pad_bank.py <in.fsb> <out.fsb> <length>")
        raise SystemExit(2)
    src, dst, length = sys.argv[1], sys.argv[2], int(sys.argv[3])
    data = open(src, "rb").read()
    if data[:4] != b"FSB5":
        raise SystemExit("not an FSB5 bank: " + src)
    if len(data) > length:
        raise SystemExit("bank is %d bytes, pair is %d" % (len(data), length))
    # The FSB5 data size at 0x14 must cover the pad, or parsers reject the
    # file as truncated. The sample headers still stop before the pad.
    header_size, names = struct.unpack_from("<II", data, 0x0C)
    data_size = length - 60 - header_size - names
    out = bytearray(data)
    out += b"\x00" * (length - len(data))
    struct.pack_into("<I", out, 0x14, data_size)
    with open(dst, "wb") as f:
        f.write(out)
    print("padded", len(data), "to", os.path.getsize(dst), "data size", data_size, "->", dst)


if __name__ == "__main__":
    main()
