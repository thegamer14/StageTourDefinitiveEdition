"""Compare the in-memory note arrays with the dumped song file.

Usage: python compare_arrays.py <songdata.bin> <arrays_prefix>
Example prefix: Mods/dump/arrays_jeffbuckley_grace_Expert
"""

import struct
import sys


def tracks(data):
    out = []
    pos = 0
    while True:
        at = data.find(b"STtk", pos)
        if at < 0:
            break
        length = struct.unpack_from("<I", data, at + 4)[0]
        out.append((at + 8, length))
        pos = at + 4
    return out


def find_block(data, track_list, block):
    probe = block[:24]
    for start, length in track_list:
        idx = data.find(probe, start, start + length)
        if idx >= 0:
            return idx, idx - start
    idx = data.find(probe)
    return (idx, None) if idx >= 0 else (None, None)


def main():
    data = open(sys.argv[1], "rb").read()
    prefix = sys.argv[2]
    tr = tracks(data)

    for name in ("ticks", "us", "elements"):
        block = open(prefix + "_" + name + ".bin", "rb").read()
        if not block:
            print(name, "empty")
            continue
        off, rel = find_block(data, tr, block)
        print(f"{name:9s} size={len(block):6d} found_at={off} track_rel={rel} head={block[:16].hex()}")


if __name__ == "__main__":
    main()
